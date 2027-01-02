# Prepared sessions and turn timings

How a chat's first turn is made ready before its message, and how long each turn's phases take. The step they belong to
is in [Interactive sessions](interactive-sessions.md).

## Prepared sessions

A chat's first turn would wait for its workspace, its container and its agent's start. So the API is asked to prepare
them before the first message. A new chat, a draft or a chat not started asks at the composer's first keystroke: `POST
/projects/{project}/chat/prepare` (`write`; `task_key` for a task's, or for a gate's, whose chat task it creates when it
has none). A chat a button starts asks nothing: the click sends its first message. A new chat on results is not
prepared, since a button starts it. The page asks once and shows nothing of the answer
(`web/src/api/prepare-queries.ts`).

The API (`api/src/fact/api/prepared_sessions.py`) creates no run. It reserves a run id, records it in
`prepared_sessions` (one row per person and project; a gate's chat under the gated run's project) and starts the
framework workflow `fact.prepare_session` on the run's workflow queue, as for a hook. Asking again for the same chat
within 5 minutes keeps the row and its session; asking for another chat replaces it, and the replaced session's workflow
removes its workspace once its time is up, as for one nobody took. It prepares nothing, and says so, when the pool the
chat would start on is `github`, paused or full, when the chat's run is open, or when the workflow cannot start; the
first message then prepares its own, as before.

`fact.prepare_session` (`worker/src/fact/worker/prepare_workflow.py`), served by each version's workflow worker, runs on
the pool's runners with no slot and no step. It prepares only a chat (`fact.sdk.run_workspace.is_chat`: a light
workspace that plans or has an `Interactive` step, such as the project's `chat`) whose folder goes in the pool's shared
sandbox.

1. `prepare_chat` prepares the workspace of the reserved run: the shared container and the run's folder, with its
   clones. A new chat's repositories are on the placeholder branch `fact-prepared`; a task's, or a gate's chat's, on the
   work branch its run takes.
2. For a draft, `restore_session` puts its saved agent session back, unless another harness than the one the chat would
   start on ran it: a step on [several harnesses](interactive-sessions.md#one-of-several-harnesses) asks the machine
   which it can use, the
   draft's own first.
3. `prepare_agent` runs `fact-harness` with `prepare`, which starts the agent's live process
   ([Harnesses](harnesses.md#a-prepared-process)). A harness without the `prepare` capability skips it.
4. After 6 minutes (the 5 minutes a session waits, and a margin), `discard_prepared` removes the folder and its
   processes, unless a slot of that machine holds the run: the first message took it.

The first message takes the row (`prepared_sessions.take`), when it is the same person's, in the same project and chat,
under 5 minutes old, and its run starts with the reserved id, on the pool the session was prepared on while that one is
connected and not paused. Its `prepare_workspace` finds the folder ready, as a retry would, and renames `fact-prepared`
to the run's work branch, a planning session's `fact/plan/<...>` (`adopt` in
`worker/src/fact/worker/activities/prepared.py`); its first turn takes the prepared agent. A preparation that failed or
was not finished changes nothing: the run prepares what is missing.

Nothing of it lives only in memory. A runner's start removes every chat folder no slot holds, a prepared one included.
Until it is taken, the reserved run id may read the project's repositories with a GitHub read token (`runner_github`),
so the clone works.

## Turn timings

Each turn that answers a message records how long its phases took, in milliseconds, on its agent step
(`outputs.timings`), and logs one `interactive_turn_timing` event.

- `start_type`: `prepared` when the turn took a [prepared session](#prepared-sessions)'s process, `warm` when the
  session's live process took the turn, `cold_resume` when a session was resumed in a new process, `cold_start` for a
  new session. Every later turn of a harness that keeps no live process is a `cold_resume`.
- From the workflow: `save_wait_ms` (the message waiting for the last turn's save), `slot_wait_ms`, `workspace_ms`,
  `container_start_ms`, `restore_ms`, `turn_start_ms` (from there to the agent step's call: the message's record
  started, a path limit's heads read), `reply_ms` (from the agent step's end to the reply recorded), `total_ms` (from
  the message to the reply recorded, when the person has the turn back) and `checkpoint_ms` (the save after it, with the
  check).
- From the agent step: `step_start_ms` (its wait for a worker, from Temporal's times), `agent_start_ms` up to the
  request reaching the model, made of `inputs_ms` (the prompt rendered), `files_ms` (the step's inputs recorded, the
  request's files written and the harness command resolved, side by side) and `command_ms` (the command started, up to
  the request); `first_token_ms` from there, `model_ms`, as the harness reports it, and `finish_ms` (from the command's
  end to the step's: its transcripts stored, its outcome recorded).

fact's own part of a warm turn is everything but `first_token_ms` and `model_ms` up to the reply: before the model,
`turn_start_ms`, `step_start_ms` and `agent_start_ms`; after it, `finish_ms` and `reply_ms`. The target is about 2 s for
both together ([Interactive sessions resume fast](../spec/planning-sessions.md#interactive-sessions-resume-fast)).

What fact does before a warm turn's model, in order: the person's message's record starts, without the turn waiting for
it; a path limit's heads are read (`branch_heads`); the agent step is scheduled and picked up; it creates its step row,
reads a handoff note when the run has one, and renders the prompt, its template, shared texts and answer schema read
side by side; then it records its inputs (`prompt.md` and the step row), writes the request's files and resolves the
harness command side by side; then it starts `fact-harness`, which hands the message to the live process. After the
model: the step reads the result, stores both transcripts, records its outcome, and the workflow records the reply.

A phase that did not apply is left out. `container_start_ms` exists only for a new container.

Only the workflow sees the whole turn, and only the activity sees the harness's events. Each measures its part on its
own clock, and the workflow joins them once the turn ended.

The opening turn is timed from the run's start, so it counts the workspace's preparation and a resumed draft's restore.

A turn's agent step reads the harness's events every 100 ms and pushes them to the API at once. It also logs how long
the first text took to get there.
