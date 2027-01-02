# A run's page

What a run's page reads and shows in the web app. The other pages are in [web pages](web-pages.md).

It reads the run and, while it goes, its live status from the workflow. It answers what the run needs, then shows its graph and steps, what it left (the handoff note, then the agents' assumptions, folded), what it used (usage, scores), its details and the task's earlier runs (`run/run-column.tsx`). On a narrow window the details come last.

Run now appears on the task's newest work run when it failed, whatever chat followed it, under
the same rules as on the task's page.

An instruction added to a run shows as queued until a session takes it, then in that step's Instructions tab. Open in Temporal shows to factory admins only: the API gives the link to no one else.

Usage has a row per step attempt that used tokens, then totals per harness and model. The browser computes them from the run it already read, with a copy of the Python code Insights uses (`fact.core.step_usage`). Both are tested on one shared case, so the two pages count a step's tokens and cost alike; the alternative was another endpoint.

Insights counts finished steps only, so a running step's tokens show here first.

The model shown, in a step's details and both tables, is the main one that answered, else the one the code asked for, after its provider when the code names one (`openrouter · z-ai/glm-5.4`). The totals group by harness, provider and model; [Insights](insights.md#cost-and-time) groups by harness and model alone. The row says under it how many other models answered, and which one was asked for where it differs. A step's details list each model that answered, when several did, with its calls, tokens and cost.

## A run on a narrow window

Below 1024 px a **Steps | Graph** switch shows the steps first (`run/steps-list.tsx`): a row per attempt with its state, time, cost, attempt number and how much failed. The last comes from what Wait for CI records (`outputs.failures` of `outputs.checks`); another step's row has its state alone, since no other step records a count.

Under them the handoff note is an open card, and Usage, Scores, Previous runs and Details are folded cards, each with its one figure. Usage is an item per session (`run/usage-list.tsx`), which opens on its token counts.

A step opens in the run's place (`run/step-page.tsx`), full screen with no bottom bar. It says first what the step does, when the run's manifest has a [description](workflows.md#stages-and-the-manifest) for it. Its state, time and cost open its details, and its attempt opens the others and the checkpoints that went wrong. The run's page stays mounted behind it, hidden, so Back finds it as it was. Opening a step adds a history entry marked `listBehind`, as an Inbox item does, and going to another attempt replaces it, so one Back leaves the step.

The step's tabs are one button opening a sheet (`output/narrow-output.tsx`). The open tab puts its search and download beside that button through a context (`output/output-bar.ts`), since the tab owns them and the page has one row for both. The error stepper is docked at the bottom, and a subagent takes its parent's place. A log, a diff and a call's text scroll sideways in their own box, never the page.

## Run graph

The graph draws the stages of the version that ran, from the run's own manifest, plus any stage a step ran that the manifest does not list, on rows of their own under the rest. An old run therefore keeps its shape.

Its shape is what the manifest declares (`lib/graph-shape.ts`, from each stage's [place](workflows.md#stages-and-the-manifest)): the main path, the alternative paths, the failure loops, the stages any agent step can lead to. Each alternative path is a chip under the main-path stage it leaves from. In a run (`lib/graph-places.ts`), an attempt belongs to a chip under the last main-path stage begun before it: the declared chip when that is the declared stage, else one of its own, `<stage>@<under>`, so nothing in `web/` knows which steps run at two places. Insights keeps the declared chip alone: the version's moves do not say which stage a step reached through another came from.

The edges (`lib/graph-moves.ts`) are the main path, a stem to each chip, and the moves back. A run's graph has the moves back that run made, each once with its count. In Insights they are those the version's runs made ([edge shares and moves](insights.md#edge-shares-and-moves)), or the declared ones before any run. A move to the next main-path stage counts on that edge; one over other stages is a `jump`, an edge of its own over the row, and leaves those between untaken. A step that goes back to the stage it hangs under is a move back like any other, up beside it. Insights draws no jump, and a chip's way back only while brought out; a failed stage's (`loop`) always, beside its label.

A stage that asked a person has a chip of its own for it, by the id `needs_human@<stage>`, since several stages of one run may ask.

The page reads the version's moves once per load, before it draws the graph (`lib/use-first.ts`); if that read fails, the graph is drawn without them. On a run's page they only give a node, from the start, to a stage the manifest does not list, so the run reaching it moves no other.

Where the nodes go comes from that shape and the canvas's width (`lib/graph-grid.ts`), so a run following it moves no main-path node. The chips a run adds (a person asked, a stage `hidden_until_started` it ran) make their row taller. Edges run where no node stands: under a row, over it, or in the gap beside a column (`lib/graph-routes.ts`). A general layout library was dropped for this: it placed nodes from the edges, so each edge a run added could move them.

A folded stage is no node and no row of the steps table (`lib/folded-steps.ts`), nor a stage of Insights. Its step belongs to the last step begun before it that is not folded: its warning (`outputs.warning`) shows on that step's node, row and panel, and it is a tab of that panel, after the attempt it follows, only when it warned or did not pass. The panel's title and description stay those of the step it belongs to.

The folded step that ended the run is shown as a step of its own, on a row of the graph under the rest. The run's `end` names it, by stage and attempt ([how a run ends](run-lifecycle.md)). The page never infers it from the steps: a checkpoint that failed only warns, and the run goes on past it.

A stage `hidden_until_started` is a chip only where the run, or in Insights a run of the version, ran it.

A stage has the status of its latest attempt, since that is what the stage is now; earlier failures of a loop show in its count and the step panel's tabs. Its time adds up every attempt. A stage going on a machine that is gone is paused, in the graph and in the steps.

How a finished step reads comes from one function, `finishedStep` (`lib/run-status.ts`), for the graph, the steps and the step's panel and page alike. A table there gives each step outcome its reading, so an outcome without one fails the type-check. A `gate` step that ended `needs_human` is Not approved, unless the run itself ended `needs_human` at that stage and attempt (the run's `end`): then it still says it needs you. Why only a gate: an agent that is blocked, a script or a push can end `needs_human` too, and nobody declined anything there, so those steps say they need you even once over.

A main-path stage that never ran is skipped once a later one ran or the run ended. An alternative path is not needed once the run ended, once the stage it leaves from passed and the run went on along the main path, or once that stage was itself passed over. Until that next step begins, the alternative may still be what comes next.

A stage stopped at a limit shows the limit's note under its status (`outputs.limit`, [agent sessions](agent-sessions.md#a-limit-pauses-the-session)): the latest attempt's, or the previous one's while the latest runs.

The canvas pans and zooms. It opens on the stage running, waiting or paused and follows the run until you move it by hand.

In Insights the same graph carries numbers and no status.

## Step output

A step's panel has a tab per attempt of its stage, one per checkpoint after it that went wrong ([run graph](#run-graph)), and tabs from what the step received to what it gave: prompt, inputs, instructions, transcript, log, files edited, output. A tab with nothing to show is left out. Once the run's files were deleted (`files_deleted_at`), the transcript or the log is an empty state saying so, the tabs the step's row fills stay, and no file is asked for (`DeletedOutput`). The prompt shows as plain text, since rendering it would hide the tags the agent read.

The log and the transcript follow the step's output stream from the start, finished steps included. A dropped stream resumes where it was. Rows are rendered only while in view, so a large log stays smooth.

The transcript is built in the browser from fact's transcript events, the same for every harness ([harnesses](harnesses.md)), so it needs no API of its own. The harness's own output is a download, for debugging.

Messages show in full, and the tool calls between two of them fold into one line. A subagent is one line that opens its own transcript beside its parent's, at any depth. The bar searches, and steps through the errors.

Files edited comes from git, not from the agent's calls: what the step's commits changed, so a change made by a shell command counts, and the same change shows the same under every harness. A file links to the call that edited it when one did.

Each log line starts unstyled: colours do not carry over from the line before.
