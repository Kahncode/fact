# Harnesses

How fact runs one agent session as a program in the run's sandbox: the harness protocol, how `fact-harness` is started,
what the runner does around it, session files, and live sessions. Each harness fact ships is described in
[harness-adapters.md](harness-adapters.md); what an agent step asks of a session is in
[agent-sessions.md](agent-sessions.md).

A harness is a program, not a plugin. The worker knows the protocol and imports nothing of any harness; import-linter
holds both directions. Why: [Harnesses are programs in the
sandbox](../adr/2026-12-03-harnesses-are-programs-in-the-sandbox.md).

## The protocol

The harness reads a request file, appends events to a file, prints the agent's native output on stdout, and writes a
result file. Its environment names the files. The models are in `core/src/fact/core/harness_protocol.py`, and they are
part of the SDK snapshot, so changing them moves fact's version.

| Variable | File |
| --- | --- |
| `FACT_HARNESS_REQUEST` | the request, JSON |
| `FACT_HARNESS_EVENTS` | the events, JSON lines, append-only |
| `FACT_HARNESS_RESULT` | where the result goes, JSON |
| `FACT_HARNESS_STEERING` | a person's instructions, JSON lines; only for a session that takes them |
| `FACT_HARNESS_LOGIN` | the machine's login file that signs the session in, which every session shares; only for a harness that declares one, when the machine holds it |

### Request

The request holds the prompt, the JSON Schema the final answer must match, the model, the tools, extra arguments for the
agent's CLI, the turn limit and the session to resume.

- `tools` are in the harness's own names and rules. The session has these and nothing else; an empty list means every
  tool.
- `permission_mode` is the harness's own mode name; none means its default.
- `isolation` is `none` on the runner's own machine and `container` on `docker`. A harness may choose its defaults from
  it.
- `working_directory` is the folder the agent's CLI starts in, relative to the workspace root.
- `writable_folders` are folders outside it that the agent may write as well: a chat's `chat-files/`, `attached/` and
  `fact-api/`. Claude Code gets them as `--add-dir`, Codex as roots of its `workspace-write` sandbox.
- `keep_alive_s` asks a harness that declares `live_session` to keep the agent alive after the turn. Only interactive
  turns set it.
- `prepare`, with `keep_alive_s`, asks a harness that declares `prepare` to start the session's live agent and leave it
  waiting, its prompt unused and no model called ([A prepared process](#a-prepared-process)).

The harness itself always runs in the workspace root and keeps its session files there, outside every clone, so a
checkpoint never commits them.

### Events

| Event | Meaning |
| --- | --- |
| `message` | a message of the conversation, the prompt or the agent's text |
| `text_delta` | text as it is written, until its whole `message` replaces it; a harness may send none |
| `tool_call`, `tool_result` | a tool's call and its output |
| `usage` | the usage so far, which a step cut short records |
| `session` | the session's id, as soon as it is known, and the folder the agent runs in |
| `progress` | a line for the step's log |
| `notice` | something that happened to the session: a compaction, a limit, a retry, a background task |
| `commands` | the commands the session offers in a chat: the repository's skills and the session commands (`/compact`) |

A native line a harness neither translates nor drops as noise gives one `unknown` notice per native name and session,
and a `harness_unknown_message` warning in the step's log. What the transcript does not cover therefore shows.

A `background_task` notice's `background_task` field holds the task (`BackgroundTask` in `fact.core.harness_notices`).
Only Claude Code fills it, from its `task_started` and `task_notification` lines; an end takes what its line leaves out
from its start. A `Monitor` call's command is a `local_bash` task natively, so the call's name makes it a `monitor`. The
web reads it in `web/src/lib/background-work.ts`, tying a task to its call by `tool_call_id`.

`parent_id` places a subagent's messages and calls under the tool call it runs for. Only Claude Code sets it.

### Result

`end` says how the session ended, from a fixed set: `answered`, `no_answer`, `credential_error`, `rate_limited`,
`interrupted`, `error`, and `command` for a turn that ran a session command (`/compact`) or was refused one. The runner
never guesses it from text.

The result also holds the structured answer, the final text, the session id and the paths that hold the session, the
usage, the denied tools, a limit's reset when known, the subscription usage windows under their provider
(`usage_windows.claude`, `usage_windows.codex`, for the [usage watch](runner-pools.md#usage-watch)), the version that
ran, and the models that answered.

`served_model` is the main model: the one that answered the most calls, the latest on a tie. `served_models` lists each
one, the main first, with its calls, tokens and cost; it is empty when the harness does not tell them apart. Of the
harnesses fact ships, only [Pi](harness-adapters.md#pi) fills the list; Claude Code and Codex report the last model
their session named.

A version or a model the agent did not report is None, never a guess. An unknown cost is None too, never 0. Codex
reports no cost, so its adapter estimates one from a price table ([Codex's cost](harness-adapters.md#codexs-cost)). Why:
[a cost no harness reports is
estimated](../adr/2026-12-27-a-cost-no-harness-reports-is-estimated-from-a-price-table.md).

### Stopping

The worker asks a harness to stop with SIGTERM to its process group (Ctrl-Break on Windows), then kills it after a
grace. `fact-harness` stops its agent, killing it after 10 seconds, and writes a result ending `interrupted`, with the
session, its transcript and the usage so far (`harness/src/fact/harness/stopping.py`). Only a step's time limit does
this: a worker that shuts down kills the harness at once.

On Windows the signal needs a console the two share; without one the harness is killed after the grace, and the step
takes the session's id and usage from its events.

### Steering

A harness that declares `steer` follows the instructions file while the session runs, and gives each new line to the
agent at the earliest point it allows. It then writes a `user` message event with the instruction's id, which is the
proof of delivery.

`deliver_steering` appends the instruction once, since a retry finds its line, and waits for that event or for the
result. The workflow's half is in [agent-sessions.md](agent-sessions.md).

## Capabilities

| Capability | What the harness can do | Claude Code | Codex | Pi |
| --- | --- | --- | --- | --- |
| `resume` | resume a session it started | yes | yes | yes |
| `live_session` | keep an interactive session's agent alive between turns | yes | no | no |
| `steer` | give a running session a person's instructions | yes | no | no |
| `instructions` | take the request's `instructions` as standing rules every turn (a system prompt), apart from its prompt, and report the session's commands | yes | no | yes |
| `prepare` | start a live session's agent ahead of its first turn (`prepare` in the request), with no model call | yes | no | no |

## How `fact-harness` is started

A command that is not `fact-harness` runs as it is. `fact-harness <name>` runs fact's own harness at the version the
worker runs, so a run always uses the adapter that matches its SDK.

It is found in this order (`core/src/fact/core/fact_harness.py`):

1. In fact's own repository, the workspace's own: `uv run --project <clone>`. A run that changes a harness then uses it.
2. On a `docker` runner, the one installed ahead, by its path.
3. Otherwise `uvx` from fact's repository at the worker's commit, or at `main` when the commit is unknown.

The first is skipped while that clone holds unmerged paths. Its files then carry conflict markers, and the session that
would resolve them could not start.

A `docker` runner installs it once per runner and commit, in a volume every run's container mounts read-only. No turn
then resolves or builds it, and the agent cannot change what a later run executes.

An install that fails is logged and the step uses `uvx`. The same install is not tried again until the worker restarts.

A name fact does not ship is an error that is not retried.

A sandbox image needs `uv` and the CLI of each harness it runs. fact's stock image has Claude Code, Codex and Pi, and so
does fact's own `python` sandbox, built on it.

## The runner's side

Each attempt of an agent step gets its own folder, `<root>/.fact-harness/<stage>-<attempt>/`, made afresh and outside
every clone. On `docker` it is in the container, and read and written through the runner.

The command runs through `Runner.exec` with the protocol's variables and the harness value's environment. Cancelling the
activity kills its process tree in the sandbox.

stdout becomes the step's `transcript.jsonl`, stderr goes to its log, and the events file is mirrored to the step's
`events.jsonl`. All are scrubbed and sent while the session runs ([artifacts-and-streams.md](artifacts-and-streams.md)).

The events file is read every 2 s, and every 100 ms for an interactive turn, whose reply is pushed to the API as it is
written.

The events give the step's heartbeats their progress: the turns so far, the session id and the phase.

A poll's text deltas are written as one line, so the live file grows by a line per poll and not per token. An end of
that line that could begin a secret is held until the next deltas, so a secret split across two polls is scrubbed whole.

Once the session ended, the stored `events.jsonl` is written again without its deltas, since each whole message repeats
its text. A reader following it live sees it shrink and reads it from the start.

`fact-harness` exits 0 whenever it wrote a result, and 2 when the protocol's variables or the request are missing. A
harness that wrote no result fails the step with the end of its stderr.

When the worker stops during a session, the activity fails as interrupted with the session id, so the next attempt
resumes it.

## Session files

The result names the paths that hold the session. The agent step records them in the workspace, under
`.fact-harness/sessions/`, so nothing else needs to know where a harness keeps its sessions.

`save_session` puts those files in the artifact store as one bundle, `runs/<run>/sessions/<session>.jsonl`.
`restore_session` writes each one back at the same path in the next workspace.

The bundle is scrubbed of secrets before the upload, so a resumed session has the scrubbed text.

A run saves its session before a long wait. A planning run that stops saves it too, and the next run of its draft
restores it from that run's key. A file missing then fails at once, and the step opens a new session.

## Live sessions

An interactive turn on a harness that declares `live_session` reaches an agent process kept alive in the sandbox,
instead of starting one and loading the session again. Only Claude Code's harness does it
(`harness/src/fact/harness/claude_code/live.py`).

The first turn starts a small relay process, detached so that the end of the harness does not end it. The relay holds
one `claude`, listens on `127.0.0.1` with a random token, and records itself under `.fact-harness/live/`. Each turn
connects, sends its message, and reads the stream as it would a batch run's.

A turn uses the recorded process only when all of these hold, else it asks that process to stop and starts a new relay
that resumes the saved session:

- it accepts the connection;
- it has the same launch: arguments, environment and working folder, the resumed session and the GitHub tokens aside,
  since those tokens change at every command;
- it is under 40 minutes old.

The process is a speed cache and nothing more: losing it costs one slow turn. The harness writes the session file as it
goes, so nothing a run needs lives only there.

The age limit keeps it from outliving the GitHub read token its environment got at its first turn, which lasts an hour.

The relay is started in the sandbox by the harness. A server in the worker would tie a session to one worker process and
lose it on every deploy. A named pipe cannot tell a dead reader from a slow one and does not exist on Windows.

The standing rules and the answer schema are not launch arguments: the first turn gives them to the process with Claude
Code's `initialize` control request (`appendSystemPrompt`, `jsonSchema`), whose answer also lists the session's
commands, so a live turn runs no separate command listing. The record keeps a hash of them (`setup`), fixed for the
process's life: a turn with other rules or another schema starts a new process.

### A prepared process

A request with `prepare` starts the relay and its `claude` and answers at once, with no message and no model call
(`prepare_live`). The relay is recorded as `live/prepared.json`, with the session it resumes, if any. The first turn of
the same launch takes it: it becomes the session's record, the turn gives it its rules and schema, and its result says
`live_prepared`, which times the turn as `prepared`. A turn of another launch (another model, another session) asks the
prepared process to stop and starts its own. A prepared process left alone ends after its `keep_alive_s`, as any relay.

### How a live session ends

The relay ends its agent and itself in any of these cases:

- no turn came for `keep_alive_s`, which is the interactive step's `idle_stop`;
- its record was removed;
- a turn's connection closed before its result, as a cancelled activity does;
- it was asked to stop;
- the agent exited.

A live process is asked to stop, with its token, and never killed by the pid its record names. A record outlives a
process that died uncleanly, and by then its pid may belong to another one.

Removing a workspace on the runner's own machine first asks every recorded process to stop. On `docker` the container's
removal ends them. A chat shares its container with others, so only the processes running in its own folder are killed.

A relay takes one turn at a time. Lines the agent writes between turns go to the next turn's raw transcript, the last
1000 of them, and are not part of its result.
