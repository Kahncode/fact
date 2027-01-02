# Agent sessions

What an agent step does: which harness it runs, what its prompt holds, how its answer becomes an outcome, when it is
resumed, how it asks a person, and how a person's instructions reach it. The program that runs the session is in
[harnesses.md](harnesses.md).

Sessions run through `AgentSteps.session` (`sdk/src/fact/sdk/agents.py`), for the `Agent` step type and the framework's
own steps alike. Each one is the `agent_step` activity on the machine that holds the run's workspace.

## Choosing the harness

A harness is a value in the project's code: `claude_code(...)`, `codex(...)`, `pi(...)`, or `harness(...)` for a
project's own program. It names the command, its environment, arguments, model, provider, tools and capabilities. The
provider is only recorded and shown on the step; `pi()` also passes it to Pi, as the argument `--provider`.

A call's harness wins (`await self.implement(harness=codex())`, on `Agent`, `Checks` and `ChangeSet`), for the sessions
that call starts alone ([workflows.md](workflows.md)). Then comes the step's own harness (`Agent(harness=)`,
`Interactive(harness=)`, `converse(harness=)`), then the workflow class's `harness`, then
`fact.sdk.step_defaults.HARNESS`, which is Claude Code on sonnet.

No workflow file and no `project.yaml` sets a harness or a model, and nothing routes a step to a model by data.

### Chosen from what the machine has

`harness=` also takes a chooser, an async function of the run that returns a harness
(`sdk/src/fact/sdk/run_machine.py`): on a call, an `Agent` or the workflow class. An `Interactive` step takes only the
list below, never a function ([a chat on one of several harnesses](interactive-sessions.md#one-of-several-harnesses)).

`first_usable([claude_code(model="opus"), codex()])` is the usual one: each session takes the first of the list its
machine can use, and the first of all when it can use none, whose session then says what is missing. As a list, it is
read without a run, so a run goes only to a pool that has one of them ([which harnesses a run
needs](scheduler.md#which-harnesses-a-run-needs)). What a function of the project's own returns is known to its run
alone: it works on any pool and its runs are not filtered by it.

A chooser is called before every session, a resume included, once the pool's hold was waited out and the workspace is on
the machine that runs the session. It asks that machine:

- `await run.has_secret(name)`: whether the secret is in the pool's env file, the runner's `.env` or its environment.
  Yes or no, never the value.
- `await run.can_use_harness(value)`: whether the harness's CLI is there (on `PATH` on `local`, in the run's container
  on `docker`), one of its sign-ins, and every secret its `env` references.

Both are activities on the workspace's machine (`worker/src/fact/worker/activities/machine.py`), and raise
`RuntimeError` while the run holds no workspace.

A session resumes only on the harness that ran it. When the chooser returns another one, as after a wait that moved the
run to another machine, the step starts over with its first context (and the person's answer, when it waited for one).

The project check knows nothing of what a chooser may return: a project's own sandbox image is not checked for its CLI.

### What a session may do

The only tools a session gets are the harness value's `tools`, in that harness's own names and rules. An empty list
means every tool.

A step that resumes its session needs a harness that declares `resume`: an `Interactive` step, or an `Agent` that may
ask a person. `fact.sdk.check` and the worker's loader enforce it. Retries on a harness without `resume` start the
session over with its first context.

## Secrets

A harness value references a secret by name only (`secret("ZAI_API_KEY")`), so no value reaches a Temporal payload. The
runner fills it when it starts the command, gives it to that command alone, and scrubs it from the step's log,
transcripts and result.

A value also declares its sign-ins in order (`Harness.sign_ins`), the subscription first. The session gets the first the
machine holds and never falls back to another. The variables of the others are set empty, and the harness leaves an
empty one out, so a key in the worker's own environment never wins over the subscription. A sign-in that is a login
file, such as Codex's, reaches the command as a path in `FACT_HARNESS_LOGIN`, never as a value. Which they are is in
[harness-adapters.md](harness-adapters.md).

A secret the runner cannot supply, or no sign-in at all, ends the session `credential_error` before it starts, naming
the secret, and never refuses the project version. It is a [runner configuration
error](runner-pools.md#runner-configuration-errors). Where values come from is in [secrets.md](secrets.md).

On a `local` runner the command also inherits the worker's environment.

## The prompt

A step's prompt is `.fact/prompts/<name>.md` of the home repository, read from the run's own clone. The name is the
workflow file's `prompt` for the stage, else the code's, else the stage id.

Reading it from the clone makes a prompt change travel with the code change on the same branch and be reviewed in the
same PR. A prompt the home lacks comes from its base's `.fact/` (`extends`).

A run of one of fact's [built-in workflows](builtin-workflows.md) reads its prompts from `builtin/.fact/` of the
worker's own version, never from the workspace, which holds the project's repository.

### The task block

Every new session's first prompt starts with the same block, which the framework owns: the task's key and title, its
labels, its description, its acceptance criteria, and the handoff note of the task's last work run. The step's own
prompt follows it.

The block holds no comments, parent or dependencies. Comments are untrusted input, and only the task's own text goes in.

One block for every prompt replaced placeholders that each prompt chose by hand: they drifted, so some steps missed the
criteria or the note. A prompt that still names one of them (`$task_body` and the like) fails with a message saying to
delete it, rather than silently losing the task.

A handoff note that cannot be read is left out, and the step's log says so.

### Placeholders

Prompts are rendered with `string.Template`. The values are `$context`, `$workspace`, `$stage_id`, `$sdk_api` (the SDK
snapshot of the worker's version) and `$shared_<name>` (the whole of `.fact/prompts/shared/<name>.md`). `$$` is a
literal `$`.

`$sdk_api` and the shared texts are recorded on the step as a note, not as text. How to write prompts is in
[`.fact/prompts/README.md`](../../.fact/prompts/README.md).

An unknown placeholder, a missing prompt or shared text, an unsafe name or an invalid schema file fails the step without
a retry: a retry cannot fix a configuration mistake.

A resumed session gets no block and no template: only the person's message, or a short text saying why the session
stopped.

### The answer schema

Every session must end with a structured answer. The base schema has a `status` (`done`, `nothing_to_do` or `blocked`),
a `summary`, and the optional `reason`, `blocker`, `human_need`, `action`, `question`, `options` and `retryable`.
`.fact/prompts/<name>.schema.json` adds properties; the base's own always win.

An exit code cannot tell finished work from an explanation of why it could not be done, hence the schema-checked answer.

`reason` is required with `nothing_to_do`, and the outcome enforces it rather than the schema: Codex's strict mode does
not take JSON Schema's `if`/`then`.

### What the step records

The step's row holds its inputs: harness, model, prompt name, template, the context values whole, and the session it
resumed. The prompt sent is the artifact `prompt.md`. A person's instructions are a field of their own.

The row also holds the provider the harness value names, and what the agent's CLI reported: the harness version, the
main model that answered, and each model that answered with its calls, tokens and cost when the harness tells them apart
([the columns](database.md)).

## Running the session

The agent starts in the clone when the workspace holds exactly one repository, so its CLI loads that repository's
`AGENTS.md`, settings and skills as a developer's session does. With several repositories, and in factory runs, it
starts in the workspace root.

Limits come from the project's `step_defaults.agent` over the SDK's: 60 minutes, 300 turns, and 3 resumes past a limit
(`max_continuations`; [a limit pauses the session](#a-limit-pauses-the-session)). `permission_mode` is unset by default,
so the harness chooses one for its sandbox.

Sessions run headless: nothing ever waits on an approval. A denied tool call is logged and kept in the step's
`permission_denials`.

The raw transcript and the event file are uploaded when the session ends, on an error or a stop too.

A step declared `writes=False` never checkpoints. One that moved a branch head gets a warning.

## The outcome

| How the session ended | Step outcome |
| --- | --- |
| `answered`, `done` | `passed` |
| `answered`, `nothing_to_do` | `passed`, its reason the summary; `failed_error` without a reason |
| `answered`, `blocked` | `needs_human` |
| `answered`, but the answer does not match its schema or is over 64 KiB | `failed_error` |
| `no_answer` | `failed_error` |
| stopped at the step's time or turn limit | `stopped_by_monitor`, `outputs.limit` saying whether the session is resumed; one that answered while it was being stopped at its time limit keeps its answer's outcome |
| `credential_error` | `failed_error`, marked `session_end: credential_error`; `missing_secrets` names the secrets the machine lacks, when that is why |
| `rate_limited` | `failed_error`, naming the limit and its reset when known |
| `error`, a command that cannot start, no result written | `failed_error` |

The exit code alone never makes a step pass.

A session that answered also returns its final text, cut at 64 KiB with a notice. An interactive turn shows it when its
answer has no `reply` ([interactive-sessions.md](interactive-sessions.md)).

A limit has an outcome of its own because it is a guard fact imposes: "stopped by our limit" is not "the agent broke".

An answer that does not parse as the step's `answer` model also makes the step `failed_error`.

## Resuming and retrying

Temporal never retries an agent step. `AgentSteps.session` decides (`sdk/src/fact/sdk/sessions.py`), and each resume is
a new attempt of the stage.

- **Interrupted worker**: the worker stopped or died during the session. The session is resumed, at most once. The
  heartbeats carry the session id, so a dead worker's session is found.
- **Retryable block**: the agent answered `blocked` with `retryable: true`. The session is resumed after a durable 2
  minute timer, under the same limit of one resume.
- **`failed_error`**: tried once more, counted apart, resuming the session when there is one.
- **Runner configuration error** (`session_end: credential_error`): no retry; the pool is paused, and the run resumes
  the session, or starts it again when nothing ran, on the next pool that can take it, or on the same one once a person
  resumed it ([runner pools](runner-pools.md#runner-configuration-errors)).
- **Usage limit** (`session_end: rate_limited`): no retry; the run resumes the session on another pool, or after the
  reset, as often as it is refused ([usage](#usage)).
- **The step's time or turn limit**: committed and resumed while it makes progress, counted apart
  ([below](#a-limit-pauses-the-session)).
- **Any other block**: final.

A caller may take a blocked answer back first (`hand_back`): it is then neither resumed nor asked about, and goes to the
caller marked `handed_back`. Or the caller returns it with a note added to the question, and the person is asked at
once, with no resume. The CI fix's slot uses it to re-run the failed jobs when the session found a cause outside the
change ([CI and review](ci-and-review.md)).

An interrupted worker is fact's failure, not the agent's, so it must not cost the task. Only the agent knows whether its
block is temporary, so it says so, but the workflow caps it, since agents are optimistic about their failures.

One more try of a failed step costs far less than a run started again from a fresh clone.

A session a person answers is resumed as often as it asks; those resumes are not counted.

### A limit pauses the session

The design is in [the spec](../spec/observability.md#a-limit-pauses-an-agent-session). The worker decides and the
workflow follows:

1. `agent_step` counts the time limit from its own start. At the limit it asks the harness to stop
   ([harnesses.md](harnesses.md#stopping)) and gives it 30 seconds to write its result, then kills it. The turn limit is
   the harness's to enforce, and its result says so.
2. It compares every clone's head and uncommitted files with what they were when the stretch started
   (`fact.worker.step_limits`). A state git cannot read counts as changed, since the bound still holds.
3. It writes `outputs.limit`: the limit's value, `resumes`, and a `note`. The step's log and its node in the run graph
   show the note: `reached the 60 min limit, resumed (2 of 4)`, or why it ended: `ran 4 × 60 min`, `the last 60 min
   changed nothing`.
4. When it resumes, the workflow makes a checkpoint and resumes the session with a note (`fact.sdk.session_limits`). The
   next stretch is a new attempt of the stage, with the whole limits again.

A step limited to some paths commits only those at the pause, and what it changed outside them is undone
([pushes.md](pushes.md#path-limits)). A read-only or `writes=False` session is resumed with nothing committed. A harness
that cannot `resume` ends at its first limit. After a person answers a question, the count of resumes starts again.

Temporal's own timeout is the step's limit plus 5 minutes (`LIMIT_MARGIN`), so it only ends a step whose worker cannot
answer.

A shell step has no session to resume: at its limit it ends `stopped_by_monitor`, says `ran past its 15 min limit` and
keeps its output up to then. As a check, it counts as failed, and the fix session is told of the limit instead of an
exit code.

## Usage

A step records what its harness returned: tokens, cost, turns and peak context. A cost the agent reported is kept as
reported, Codex's is [estimated](harness-adapters.md#codexs-cost), and an unknown one is NULL, never 0. Why: [a cost no
harness reports is estimated](../adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md).

A step records what its own process consumed, not a resumed session's running total, so the sum over a run's steps is
what was consumed. A step that was cancelled or crashed keeps the last usage its events reported.

The subscription windows a session saw go to the runner's usage watch, which pauses its pools before the limit
([runner-pools.md](runner-pools.md)).

A session the usage limit refused is no failure (`sdk/src/fact/sdk/pool_holds.py`). Its step is recorded `failed_error`,
naming the limit, and marked `outputs.session_end: rate_limited` with `limit_resets_at` when the harness gave the reset.
The runner pauses its pools until that reset plus 90 seconds, or for an hour
([runner-pools.md](runner-pools.md#usage-watch)). The run saves the session, gives its slot and workspace back and asks
for a slot at once. Granted another pool, it resumes the same session there with its context, as another account may
serve it; where a [chooser](#chosen-from-what-the-machine-has) returns another harness there, the step starts over.
Granted the same pool, it gives the slot back, sleeps on a durable timer until the reset plus 90 seconds (an hour when
it is unknown) and asks again. A session refused again waits again.

The refusal takes no error retry and no resume, counts toward no failure cap and sends no notification. Every harness
that reports `rate_limited` goes through it, so no workflow handles usage.

The timer comes on top of the pause because a run the pause does not hold (a chat, a run a person started during the
pause) would otherwise resume at once into the same refusal, as would any run whose runner could not write the pause.

## Asking a person

A session that answers `blocked` says what it needs, and fact asks for it (`sdk/src/fact/sdk/asking.py`; its words are
in `needs.py`). `human_need: action` gives the steps only a person can take, `human_need: instruction` a `question`,
with `options` when the answer is one of a few known ones.

A block without either asks its `blocker` as it stands, so a blocked session is never a dead end. A block with no text
at all ends the step `needs_human` with no gate.

Asking happens inside the session call, so every session gets it, fixes included. `redescribe`, `classify`, `converse`
and `dedupe` sessions never ask (`ask=False`).

1. A `needs_human` gate opens, with the need in its details. On an issue, fact also comments what it asks and how to
   answer: mention the App.
2. The run enters a long wait ([run-lifecycle.md](run-lifecycle.md)).
3. On an issue, `wait_for_answer` reads the comments every 60 s, and at once when a webhook wakes it. Only a
   maintainer's comment that mentions the App counts. Anyone else's mention gets one fixed reply.
4. Each batch of new comments runs one read-only `answer` session, which decides: `continue` answers the gate, `ask`
   posts a reply and waits again, `stop` ends the run `needs_human`.
5. The blocked session is resumed with the instructions and the thread. After an action it is told that a person did it,
   to check what it can and carry on. An answer that only names an option, by its number or its label, reaches it as the
   option's label and line (`answer_in_full`).

Answering in fact's Inbox wins over the issue: the wait is cancelled and no `answer` session starts after it.

An internal task has no issue, so it waits on the Inbox only. So does an issue fact cannot watch: no App, a permanent
GitHub error, or 30 days without an answer.

An `answer` session that fails or gives no usable answer changes nothing: the run waits for the next mention. A
permission lookup that fails is retried unless GitHub [refused it for good](workers.md#refused-calls), and never counts
the author as a maintainer.

A CI fix whose question was answered after the branch took its base is not resumed: its question was about a result on
the old head. Its answer goes to the next session as an instruction.

## Instructions a person gave

Instructions given for the task's next run (on Done, Reschedule or Run now) reach every new session of that run: one
section per instruction in its context, with its author and time. A resumed session already has them, and the run after
that gets none. How they are stored is in [task-holds.md](task-holds.md).

Add instruction sends text to a run already going (`sdk/src/fact/sdk/steering.py`). A text over 8000 characters is
refused, never cut.

While a session runs whose harness declares `steer`, the instruction is handed to that session. Otherwise it waits, and
goes at the end of the next session's context under `## Additional instructions`. An interactive turn takes none: its
person is already there.

Of the harnesses fact ships, only Claude Code declares `steer`.

The harness confirms delivery with an event that names the instruction. At the step's end, the workflow reads the
attempt's event file for each one handed over but not confirmed, and queues again those the session did not take. A
worker restart in between neither loses nor repeats an instruction.

One small window remains. If the harness is killed after the agent took the message and before its event is written, or
the event file cannot be read, the instruction may come twice. It is never lost.

The message goes on the running process's input, and the agent takes it once the tool calls in flight finish. Ending the
turn to resume with the instruction would deliver it after the work it was meant to correct. Killing the process would
lose the request in flight and cut a tool call.

Each delivered instruction is recorded once in the task's conversation, and the step lists every instruction its session
received.

## Path limits

`Agent(paths=[...])` names the only paths a step's sessions may change, and a `converse` or `redescribe` session may
change none. The step's checkpoints enforce it before any push: a step that touched another path is undone and ends
`failed_error`.

How the limit is checked, what is reset, and why read-only sessions compare with the files at their start is in
[pushes.md](pushes.md).
