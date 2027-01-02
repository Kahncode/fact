# Runs

The Runs tab, the run page with its graph, steps and actions, and how a step's output is shown. What a run is and how it
ends is in [runs.md](runs.md).

## Runs

The Runs tab lists every run of the project, those in progress first, one row per run.

- Filters: status, outcome, started by, workflow, date, workflow version, stage reached, attempts at a stage, failed
  stage, needed a person, and how its change set merged (auto merged or human review).
- It sorts by date, cost or duration.
- A run of a [built-in workflow](project-config.md#built-in-workflows) (an analysis) is marked **Built in**, and a
  filter shows or hides them.
- The filtered list is paged on the server, so any number of runs works.
- Opened from a count on [Insights](ui-insights.md), it shows that filter as a removable "From Insights" chip row, and
  its total is the number that was clicked.

One Status column says where the run stands: the status's dot, then its stage while it goes, or its outcome once it
ended. Who started a run is on its page only.

A run's status reads the same everywhere: queued, running, waiting or [paused](runs.md#a-paused-run) while it goes, else
its outcome. The status filter has Paused.

A paused run says why, under or beside its status:

| What paused it | It says |
| --- | --- |
| Its harness, by its usage reserve or a limit reached | Until Dec 30, 2026, 4:01 AM: Claude Code reached its usage limit on pool linux |
| Its pool, by a person | Until a person resumes pool linux |
| Its pool, by fact: a machine not set up, or an error of a workflow's code | Until pool linux is fixed and resumed |
| Its harness, by its project's daily budget | Until Dec 31, 2026, 1:00 AM: the daily budget is spent |
| No runner connected | No runner is connected |
| Its machine is gone | Runner build-01 is disconnected |

With several pools paused it names the one that ends first. Everything else that shows a paused run (its task, the
Queue, Home) uses these words.

Paused is grey, with the pause icon. Why not amber: amber says something waits on a person, and a paused run goes on by
itself.

## Run graph

The run page shows the workflow's stages as a left-to-right node graph, like a GitHub Actions run, drawn from the
workflow's recorded stages. It shows the **main path** first, and only edges a run can take.

- **The main path** is the graph's rows: the stages a run goes through when every step passes the first time. They wrap
  into rows like text, as many as fit the canvas, so a long workflow fills it instead of running off in one line.
- **An alternative step** (address a review, fix CI, reply to a review) is a small chip under the stage it leaves from,
  naming where it goes back to. It shows from the start, quietly, and stands out with its count once the run took it. A
  run that took it off another stage than the declared one shows it there too: the base branch is merged after Set up
  when a run resumes a branch behind it, and near the end when GitHub refuses the merge.
- **A failed check** that sent the run back is an arrow from under the check to where the run went back, with "Failed
  ×2" beside it. It shows once that happened, and is never a node: nothing ran there.
- **A step hidden until it started**, as its workflow declares it, is a chip under the main-path stage before it, only
  once it ran. The framework's check of a changed `.fact/` is one, under the last of the workflow's checks.
- **Asking a person** can happen from any agent step, so it shows only once a run asked: a chip under the stage that
  asked.
- **A folded step**, fact's or a project's, is not a stage, here or in any other view: the steps table and Insights
  leave it out. It belongs to the step it follows, and shows only when it warned, on that step's node and in its panel.
  One that ended the run by not passing shows as a step of its own, so a person sees where the run stopped. The
  framework folds its pushes: the one after a writing step (its checkpoint) and the one before the PR opens.
- Each node shows its status (queued, running, passed, failed, skipped, waiting on you, or paused when its machine is
  disconnected) and its duration. **Skipped** is a main-path stage the run passed over. An alternative step the run did
  not need is **Not needed**. Why another word: skipped says the run passed over a stage it would normally run, not
  needed that nothing called for it.
- **A step that is over never reads as waiting.** A question a person declined, or a review that asked for changes, is
  **Not approved**, and a step a person stopped is **Stopped**, in the graph, the steps table and the step's own page
  alike. Both are grey with a solid border. Why grey: nothing waits on a person there and nothing failed. Only the step
  a run ended at because it needs a person still says so once it is over.
- **What a step does**, in the workflow's own words, shows when its node or chip is hovered or focused, in Insights too.
  A step whose workflow gives no description shows nothing in its place.
- **The route the run took** is in the accent colour, and only what happened is: an arrow of the main path when the run
  went straight from one stage to the next, one line over the stages it skipped when it jumped ahead, and an arrow into
  each alternative step it took and for each way back, however many times. A chip whose step went back to the stage
  above it has its arrow up to it. A chip not taken hangs by a dashed line, and a way back not taken has no line.
- **Pointing at a node, a chip or a "Failed" label** brings out its direct links and what is at their other ends, and
  fades the rest. Selecting one keeps its links out, with nothing faded. Why only direct links: ringing every stage that
  ran again marked too much to see where an arrow goes, and each node's count says it already. The exact order of every
  attempt is the steps table's.
- The run page shows no shares: those are Insights' ([ui-insights](ui-insights.md#stages)).

Why so few lines: an edge for everything a run could do, each in its own lane, hid the main path, which is what a person
looks for first.

Why a fixed shape: edges added as a run moved, and an edge between every two stages in the list's order, drew moves that
never happen and hid the main path, and the layout shifted as the run went.

**Where the shape comes from.** Two sources, merged:

1. **The workflow's declarations**, as the stage manifest records them, now with typed edges. The order of the stage
   attributes is the main path. A library step (`Checks`, `ChangeSet`) declares its own inner shape, which of its stages
   are main and which alternative, once, in the SDK. A project `Agent` with `then=` (like `address`) is an alternative
   path off the stage declared before it. A project writes nothing more.
2. **Its runs' history**: every move the version's runs made. A move the declarations do not have (a project's `steps()`
   routing somewhere they do not say) is drawn where the run shown made it. The history also gives each edge its share
   in Insights.

Why both: the declarations draw a new workflow's graph before its first run, with no second description of the workflow
to keep in step with its code. Reading the shape from the code itself would mean running `steps()` against faked steps,
which gives the main path but no alternative. The history adds what only runs know: how often each edge is taken, and
the moves a project's own code makes.

**Only the workflow and the SDK decide how a step shows**: whether it is on the main path, off it, folded into another
step or hidden until it started, and its name ([the declarations](workflow-sdk.md)); a project's step may declare each
of them. The UI draws what the manifest declares and never knows a step by its id. Why: workflows are code, so a
project's own step must be able to do all that a step of fact's can.

The layout comes from that shape, not from the run being shown, so it does not move as the run goes. Three rare things
make one row taller: a run asking a person, a step hidden until it started, and a step stopped at its limit.

**Moving in it.** The graph is a canvas to pan and zoom, with no scrollbars. It stays at a readable zoom and never zooms
to fit, since graphs grow large. It follows the run by panning only, and never while a person pans or works in it.

A click on a node opens the step panel. Selecting a step in the steps table selects its node and pans to it.

There is no timeline: the steps table shows the steps in order, and Temporal's UI has its own.

## Run detail

The run page leads with what the run is for and what it produced. From top to bottom:

1. **The header**, shared with the task's page: the task, the run's status and why it waits, total time and cost, and
   the actions at its right with their forms opening under it.
2. **The Needs you card**, when the run waits on a person ([ui-inbox.md](ui-inbox.md)).
3. **Its outputs**: a change set's PRs with their state, and once merged whether it was auto merged or had a human
   review; a deployment's URL; the tasks it created.
4. **Instructions waiting** for an agent step, one card each.
5. **The graph**, then **the steps table**: each step attempt in order with its outcome, time and cost. A row opens the
   same panel as its node.
6. **The handoff note** the run left at its end, open, and the assumptions its agent steps wrote, folded.
7. **Usage**, then **Scores** when the run has some.
8. **Previous runs**: the task's earlier runs, in the task page's table.

The task's conversation shows here as on the [task's page](ui-tasks.md).

How a workflow decided to ask for a review is that workflow's own step, so its reasons are in that step's panel and not
in a section of the page.

**The run's details** are who or what started it, its workflow and build, when it started and ended, machine time and
time waiting on you, and its id with a copy button. Factory admins have Open in Temporal under it. They sit as a sidebar
in the window's right margin when there is room and no step is open, otherwise under the usage.

A run over three repositories shows three PRs on its open-PRs stage and three CI runs on its CI stage, each labelled
with its repository.

### On a narrow window

Below 1024 px a **Steps | Graph** switch shows the steps, the default, or the graph, never both.

- The steps are a list in order, one row per attempt with its state, time and cost. A row opens the step full screen,
  with Back to the run.
- The step's tabs are one button with the current one (`Transcript ▾`), since seven do not fit a row.
- Under the steps, the handoff note is open, and Usage, Scores, Previous runs and the run's details are folded cards.
- The error stepper is docked at the bottom, under the thumb.

Why steps first: a graph on a phone is panned to be read, and the list says the same in one scroll.

### Actions

- **Stop** asks for a reason, or terminates at once.
- **Add instruction** sends text to the run's agent.
- **Run now** shows on a failed run that is its task's newest: the [task page](ui-tasks.md)'s button, with its rules.

**Where an instruction goes.** The agent step running now gets it as a new message as soon as its harness allows;
otherwise the next agent step gets it with its context.

Until an agent step takes it, an instruction is listed in the main column as queued, oldest first. It then shows in that
step's **Instructions** tab, which lists every instruction the session received, those for the next run and those added,
each with its author, time, where it was given and how it reached the session.

That record is data on the step, never read back from the prompt.

An instruction keeps its lines as written: a line wider than its card scrolls sideways and is never broken.

### The step panel

An open step splits the run page over the whole window: the page on the left, the panel on the right at about half the
width. The panel is as tall as the window, its output scrolling inside it like code.

Its width is resized by hand (480 px to 75% of the window) and remembered. Below 1280 px it is a sheet from the right.

Under the step's name, the panel says what the step does, when its workflow describes it. On a phone, where nothing
hovers, the panel is where a person reads it.

The panel shows, per attempt:

- its state, attempt n of max, start, duration and wait on a person;
- its output, below;
- its tokens and cost;
- for an interactive turn, how its agent started (warm, cold start, cold resume) and how long each phase took
  ([observability.md](observability.md));
- links, grouped by repository: branch, PR, CI run; the issue and any preview URL.

When the step waits on a person, its Needs you card is in the panel.

### Usage

Usage shows the run's time, turns, peak context, tokens and cost in one table.

- **Per step**, the default, has one row per step attempt that used an agent or reported tokens or a cost: stage,
  attempt, harness and model, duration, turns, peak context, uncached input, cache read, cache write, output and cost.
- **Per harness / model** has the same totals per harness and model. It is offered only when the run used more than one.

Its total row adds the columns, except peak context, which is the largest step's.

A model reached through a provider the code names is shown with it: `openrouter · z-ai/glm-5.4`. A step that several
models answered shows its main one and how many others, and its details list each with its calls, tokens and cost.

The model shown is the one that ran: the one the provider served, else, when the harness reported none, the one the code
asked for. A step whose code names no model so still shows its model. Where the two differ, the one asked for is said
beside it.

A cost neither reported nor estimated reads unknown, never $0. One under a cent reads `<$0.01`, never `$0.00`. An
estimated one is shown like a reported one. The total adds the known costs and says how many are unknown. A step that
was cut short says so. Why: [a cost no harness reports is
estimated](../adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md).

Each column, the four token types included, is explained once, in its header's tooltip.

### Scores

Scores lists the run's scores: the name, with the scorer's note in a tooltip, the value, the scorer with its version,
and a link to the scoring run ([experiments.md](experiments.md)).

## Step output

Every step attempt has a log, and an agent step also has its transcript. The output is tabs, from what the step received
to what it gave. A tab with nothing to show is left out.

| Tab | Holds |
| --- | --- |
| **Prompt** | An agent step's rendered prompt, whole, as plain text, as the agent got it |
| **Inputs** | The values the step recorded: an agent's harness, model and context values, a script's input |
| **Instructions** | The instructions its session received |
| **Transcript** | An agent step's, the tab shown first |
| **Log** | The step's log |
| **Files edited** | One row per file the step changed in git, with the lines added and removed, opening to its diff |
| **Tasks** | The tasks the step wrote, **Created**, **Edited** and **Closed** apart |
| **Answer** | The agent's final answer, or another step's outputs |

Files edited is read from git at the step's checkpoint, whatever tool or command made the change, so every harness shows
it alike.

A row of Tasks is the task's title linking to its page, its key and its tracker link. Any step that filed tasks has the
tab, whatever its workflow: a report, a planning run, a run's follow-ups. A key the mirror no longer has shows alone.

### Reading a transcript

- Between the agent's messages, consecutive tool calls fold into one line that opens: "Worked 7 s · ran 2 commands ·
  read 3 files".
- A subagent is one line (name, task, status, duration) that opens its transcript in a pane beside its parent's, or in
  the parent's place when the panel is narrow. A breadcrumb shows deeper levels, so which agent started which stays
  visible.
- An edit call of any harness shows as a diff, with its lines added and removed.
- The harness's notices show as rows: a compaction, a rate limit, a retry, a background task. One fact does not know yet
  is dashed and names its native type.
- A call that only starts background work returns at once, so the work's own status shows beside it.

**Errors are never hidden.** A failed call, an error notice and the step's own failure are red, and a folded line counts
its failed calls in red. When there are errors, a stepper (`3 errors ‹ ›`) moves to each, opens the line or subagent
that holds it and highlights it.

### Log and transcript

The log and the transcript number their rows (a subagent's pane numbers its own) and share one search box, with Enter
and Shift+Enter between matches. A match inside a folded line or a subagent opens it.

There is no Follow toggle: at the bottom the view follows, and scrolling up or jumping to a match stops it. A button
then says how many rows are new (`↓ 12 new`, or `↓ Latest` once the step ended); it scrolls down and follows again.

The raw transcript is in the Download menu.
