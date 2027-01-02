# Chats on a gate and on results

A gate's chat and a chat on a comparison, an experiment or a benchmark task are chats like any other: a run of the
project's chat workflow (`workflows.chat`), started by `fact.api.chat_starts` as every chat is, on the same light
workspace, with the same ways to end ([planning](planning.md), [interactive sessions](interactive-sessions.md)). This
page says what is theirs: their task, their first context, the ending each adds and when they are over. The design is in
[asking a person](../spec/asking-a-person.md) (Talking it through) and [experiments](../spec/experiments.md) (A chat on
the results).

Why one workflow: whatever a chat was opened on, the conversation may lead to an answer, a plan or a change of `.fact/`,
and a project's changes to its chat hold for all of them. A project that names no chat workflow has none of these chats
either: a start is refused, saying what to set.

Each is about something that is not its own task, an internal task of the project whose key names it
(`fact.core.tasks.is_chat_task`). That task is never ready, no list of tasks shows it, `POST /runs` refuses it, and only
a person's message starts its run, with trigger `plan`.

| Route, under `/api/v1` | What it does |
| --- | --- |
| `POST /projects/{project}/tasks/{key}/plan` | A message to the chat of that key, as for any chat: starts its first run, resumes its draft, or goes on with its open `.fact/` PR on that PR's branch. A blank message is refused (422). 409 while its run is open: the message goes to its session. |
| `POST /projects/{project}/planning-sessions` with `results: {subject, name}` | Starts a chat on results. 409 while the subject has one open. Its `about` is another thing: what a chat [opened over a page](planning.md#session-tasks) is about, a session task's with no endings. |
| `POST /projects/{project}/chat/prepare` with `task_key` | Prepares its session while the person types ([prepared sessions](interactive-sessions.md#prepared-sessions)). |
| `POST /projects/{project}/tasks/{key}/draft/discard` | [Discards](interactive-sessions.md#discard) its draft. |
| `POST /projects/{project}/tasks/{key}/draft/end` | [Ends](interactive-sessions.md#end-chat) a chat that has nothing to write or send. |
| `GET /runs/{run_id}/gates/{gate_id}/chat` | A gate's chat: its task, its last run (none before it started) and its gate, with the question, the `human_need` and the names a choice's workflow gave its two buttons. |
| `GET /projects/{project}/results-chat` | The open chat of `?subject=&name=`, `none` when it has none; with `?key=`, that chat, ended or not. |
| `POST /runs/{run_id}/ending/start` and `/ending/change` | Takes the [ending](#the-endings-of-a-chat-on-results) its agent proposes. |

The writes need `write` on the project, so every member takes every ending.

Chats that ran on fact's former built-in workflows for them open and read as any other: what a chat is about is in its
task's key, never in its run's workflow. The next message to one starts a run of the project's chat workflow.

## A gate's chat

A gate has one chat, `fact:<project>/gate-<run id>.<gate id>`, its task created when the chat is prepared or first
written to. Its work branch is its own, `fact/plan/gate-<...>` (`planning_branch`), started from the default branch.

It plans about another task than its own. The start (`fact.api.run_start_internal.gated_run`, `FoundTask.gated`) gives
it two facts of the gated run:

- `RunInput.task_branch`, that run's branch (the task's, or a scheduled task's own for that run). Every clone has it as
  `origin/<branch>`; the context names it, and the chat only reads it.
- `RunInput.plan_task`, that run's task: what a plan says in `subject` is about it, never about the chat's own task. A
  run with one also ends in silence: no notification, nothing reported to its task (`LifecycleSteps._gate_chat`).

The API builds its first context (`fact.api.gate_chat_context`): the task and its whole conversation, the gate's need, a
choice's two button names and the question, every step of the run with what it recorded, the run's outputs and PRs, and
the chat's own conversation when a new run continues it. The question and each step's outputs are untrusted blocks, cut
through their own limit (16 KB and 4 KB), so a CI log excerpt cannot end its block.

Discard and End chat leave the chat's task open: the gate still waits. The next message starts afresh after a discard,
and with the ended conversation after End chat.

### How a gate's chat ends

Beside a plan and a change of `.fact/`, its proposal may be **the gate's answer alone**: `gate_answer`
(`ProposedAnswer`: decision and instructions) and nothing else. The chat's panel shows it to the person, who may edit
it, and the composer's button sends it through the gate's own route. A `reject` on a gate that is not a choice is Stop
the run: the run's stop route, with the instructions as its reason. No message in the chat sends it, and there is
nothing to commit.

A plan's commit does what `subject` says of the gated run's task
([planning](planning.md#what-becomes-of-the-sessions-task)). After `stays` the gate is still open, and the next message
starts the chat afresh.

`GET .../chat` says `holds_plan` while the chat holds a plan nobody committed. A gate's card reads it as the person
answers, and asks them to confirm first, since the answer discards the plan.

The chat ends with its gate (`fact.api.gate_chat_ends`). When the gate's step finishes (`PATCH /steps/{id}`), or the
gated run ends other than `failed` (`PATCH /runs/{id}`), the API closes the chat's task `completed`. After the response
it settles what the chat did not commit, as an answer on a task does: its `proposal` output is marked `answered`, its
open run stopped with that reason, and its work branch deleted, which closes a PR a failed commit left open. The branch
stays while a `.fact/` PR the chat opened from it is in review: that PR is reviewed on GitHub, and the closed chat takes
no more messages.

A chat whose commit is running is left alone. That commit answers the gate or stops the gated run, so it closes the very
gate its chat ends with, and stopping the run there would cut its own commit short. If the commit fails after all, the
chat is settled when its run ends.

A run that failed leaves its [question open](gates-and-notifications.md#a-run-that-fails-with-a-gate-open), so the chat
goes on, its context saying that the run failed. The answer ends it, as above. When the question resolves with no answer
(the label removed, the task closed or started again), the foreman's next pass over the project ends the chat
(`end_closed_gates`).

## A chat on results

Its task is `fact:<project>/results-<subject>.<name>.<n>` (`fact.core.tasks.results_keys`): `comparison.12`,
`experiment.short_plan` or `benchmark.bench-3`, then which of the subject's chats it is. The key names the subject, so
nothing else stores it. A subject has one open chat, the newest open task of its keys, which Chat opens (where it
stands: `fact.api.results_chat_states`). A message to one that ended starts the subject's next, with the old
conversation when that one was committed or ended by [End chat](interactive-sessions.md#end-chat), which closes its task
`completed`.

The API builds its first context (`fact.api.results_chat_context`): the results as the analysis reads them, the latest
reports, the endings this chat may propose, and the experiments, variants and benchmark tasks they may name.

Each time its workspace is prepared, `write_results` writes the subject's newest runs (60 at most) and the transcripts
of their agent steps (100 at most, the last 100 KB of each) in it, `results/runs.md` and `results/<run
id>/<stage>-<attempt>.md`, outside the clones. The worker fetches them over HTTP from the API's runner routes, so
nothing of them is in a Temporal payload. One that cannot be read is named in the index, and the chat goes on without
them all when the write fails.

### The endings of a chat on results

Its agent may propose one `ending` as part of its proposal (`fact.core.results_endings`), which does nothing by itself.
The chat's `offer` is that ending worked out against the project as it is now: its button's name, the runs it would
start, and why it cannot be taken, if it cannot. A chat takes one ending.

- **Run more, Compare and Run** start runs (Run more, as Compare, a new comparison that takes the runs already done)
  through the code the pages use (`fact.api.comparison_asks`, `fact.api.benchmark_fills`), so a run already done is
  never repeated. Compare sets the variants named beside the default, on the project's pool of the highest priority. A
  chat on a comparison of pools alone may propose Run more only. The count is worked out again at the click. When it is
  no longer the number the button said, the answer is a 409 and nothing starts. Then the chat is over: its task closes
  `completed` and its run is stopped, as a gate's chat's.
- **Ship, Try on live runs and Drop** go on in the same chat. The session gets the instruction as a message (`send`,
  with the button's name as its `label`), which the conversation shows as that button; a draft goes on in a new run, the
  instruction its first message. The agent then changes `.fact/` as in any chat, and the commit opens [its
  PR](planning.md#a-fact-change).

The ending taken is recorded on the run (`ending` output, `TakenEnding`) once the session took the message. One the
session refuses (a turn is running), or does not answer in time, records nothing, and the button stays.

Why a click takes it and not the agent: whoever asks the agent, runs that cost money and changes to the project's
workflow start from a person's own action, through a route with its own policy.
