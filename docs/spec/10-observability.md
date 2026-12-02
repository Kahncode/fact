# Observability

Every step attempt writes one row with its timing, tokens and cost, plus a log file and a transcript; the UI reads these, and Temporal history is only for debugging the engine.

**How data flows**

1. A step activity reports to the factory API when it starts and ends (one `steps` row per attempt: a short `name` telling apart steps that share a stage, such as the check `lint` or `test` in `checks`, or the prompt `implement` or `fix_checks`; timings, tokens, cost, outcome, inputs, outputs). `inputs` is what the attempt received, recorded at its start, whole and structured (`fact.worker.step_inputs`): an agent step's context values, whole as the agent got them (a context fact had to cut first, such as a fix session's failure context over 32 KB, carries the cut's notice, `fact.core.types.cut_text`, and is listed in `warnings`, shown in the step's log and at the top of its panel), harness, model, prompt name and template, its resumed session if any, and `prompt_artifact`; a Script step's `argv`, `repo` and `input` (its `FACT_INPUT`; over 64 KiB, `input_artifact` instead); a check's name, repository and commands; a gate's stage and details; the workspace's task and repositories, a push's branch, a CI wait's PR and head. Nothing else about a step goes in the database.
2. Its log and agent transcript are files in the artifact store at `runs/<run>/<step>/<attempt>/`: `output.log`, `transcript.jsonl`, what the step received too large for its row (an agent step's rendered prompt `prompt.md`, named by `inputs.prompt_artifact`; a Script step's `input.json` only when over 64 KiB) and other artifacts such as diffs; the row keeps only their keys. A stopped run's handoff note is stored per run, at `runs/<run>/handoff.md`.
3. **Live (decided 26 Nov 2026, M4):** while the step runs, the worker sends new log and transcript text to the API about once a second; the API appends it to those artifact files and pushes it to open log panels over SSE. The upload at step end stays as a final reconcile. Built (#21): the append, `PATCH /api/v1/artifacts/<key>?offset=N` (idempotent at an offset already written, 409 past the end), and each file's current size (`HEAD`, `Content-Length`; a reader resumes with `Range: bytes=<size>-`). Since #112 the runner no longer appends through the API: it re-uploads each file whole through a presigned URL (S3 has no append), at most every second and paced by its size, and the stream polls the store every second when it is S3; `PATCH` stays on the local store only. The SSE push is built (#22): `GET /api/v1/steps/<id>/output/<log|transcript>/stream?offset=N` (`fact.api.routers.stream`) sends the file from the offset, then each appended chunk, and `end` once the step has ended and the file is complete.
4. Every past run stays inspectable: its stages, every step attempt, and each attempt's log, transcript and artifacts.

The `events` table and `POST /runs/{id}/events` from M0 were never used; #17 removed them (migration `a4781e504925` drops the table).

**What is measured**

| Measure | Per | Note |
| --- | --- | --- |
| Machine time | step attempt, run | Activity start to finish |
| Human wait time | gate, run | Gate opened to answered; kept apart from machine time |
| Queue time | step | Scheduled to started; shows a saturated worker |
| Tokens and cost (USD) | step attempt, run, project, day | From the harness only; a cost the harness did not report is unknown (NULL), never estimated |
| Turns and peak context | step attempt, run | Agent steps: turns are model calls over the whole session; peak context is the input of its largest turn (a run shows its largest step) |
| Attempts and loops | step, run | e.g. implement ran 3 times before tests passed |
| Human touches | run | Gate answers, extra instructions, manual commits; the metric Warp tracks |
| Outcome | run | Generic, whatever the workflow: succeeded, nothing_to_do (succeeded with nothing to do: no output), failed, needs_human (gave up, such as an exhausted checks loop), stopped (a person stopped the run). The change set's open, merged and closed are states of its output, not outcomes |
| Outputs | run | What the run produced, recorded by its steps: a change set and its state, tasks created, a deployment and its URL, and so on. Built: table `run_outputs`, `PUT /api/v1/runs/{id}/outputs/{key}` and `GET /api/v1/runs/{id}/outputs`, shown by the UI's Runs page and run page; the change set is the only output type so far |

Logs and transcripts are kept forever for now, like rows; a retention setting can come later if storage grows.

### Capacity and monitors

Every job runs on a runner pool with its own concurrency cap. Budgets and a pool's pause decide whether a queued job may start.

**Runner pools.** A pool is a place where runs execute: your PC (clones or local containers), GitHub-hosted runners, Daytona, and so on. Each run gets one runner from its pool, an environment holding its workspace where all its workspace steps execute, disposed of when the run ends. A pool has one cap, `max_concurrent_runs`, set where the project configures its pool (`runner_pool` in `.fact/project.yaml`); the scheduler starts no run on a full pool, so extra work shows as Queued. Task queues only route a run's steps to its runner; they cap nothing. A project picks its pool; v0 has one pool, your PC (`local`). There is no factory-wide or separate project cap.

| Cap | Scope | When reached |
| --- | --- | --- |
| Concurrent runs | Per runner pool (the pool's `max_concurrent_runs` in the factory settings, shared by every project naming the pool in its `runner_pool`) | The cap counts concurrent runs only (queued or running, `05-domain-model.md`): a run waiting on a person holds no slot, and a run resuming from a wait queues for a slot like a start, never going over a cap. The scheduler starts no new run until a slot is free. Built (#119): `max_concurrent_runs` (default 2) counts the runs holding a slot (`runs.holds_slot`); a run gives its slot back before a gate, a question, a review wait or a usage pause, though it keeps its workspace through the wait until #236, and asks for one again (`wants_slot`) when it has compute to do; a run started by hand with Run now is not held back |
| Failed runs in a row (M2-14) | Per task | The scheduler retries a task whose runs failed until `concurrency.max_failed_runs` (default 3) failed in a row, counted back to the latest run a person started; then it holds the task until Run now starts it by hand. On an issue (issue 73) each hold is the `fact:needs-human` label with a `task_held` notification: the run ends needs a person, stopped, PR open or closed add it, and the run end that reaches the failure cap adds it once; removing the label releases the issue (`08-planning.md`, The label is the hold) |
| Budget (USD) | Per project in USD per day (a project setting), optional per-run cap; Claude Code spend read from its own usage reporting | Alerts at 50% and 80%; at 100% new steps wait and you are notified |
| Pool pause (2 Dec 2026) | Per runner pool | A pool can be paused until a time (`19-cloud.md`, A runner pool can be paused): the runner that holds a harness account writes it when a Claude window reaches the share left to the person (`claude.reserve`: 90% of the five-hour window, 95% of the weekly ones by default), until that window's reset plus 90 s, and a person can set or clear one through the API; a pool whose `blocks` name a paused pool is unavailable too. The scheduler starts no new task in an unavailable pool; runs already going, slot grants, polling and a person's start are untouched. The factory stores no usage windows. A step the account refuses fails like any failed step: no run-level wait and no `usage_wait` notification. With `ANTHROPIC_API_KEY` (API billing) nothing is read |

**Run queue (M5.3; revised 28 Nov 2026).** The queue is a query, not a table: there are no stored entries to keep in step with the tasks.

- **A slot covers compute, not the whole run.** A run holds a slot from its grant until it enters a long wait: a gate, a question, a review, a usage reset. Before the wait it releases the slot; when the wait ends with work to do (a gate answered, changes requested, the reset passed) it marks itself `wants_slot` (on its run row) and waits for the `slot_granted` signal. Waiting for CI is not a long wait (decided 29 Nov 2026): it takes minutes and a red CI needs the workspace at once, so the run keeps its slot and its workspace through it. Work that needs no compute (a merge once CI is green) takes no slot. A run started by hand takes a slot like any other.
- **Order:** `start_next(pool)` (`08-planning.md`) grants the pool's `wants_slot` runs first, oldest first, then picks a new task from the task mirror by effective priority, issue number and id. A run already under way always goes before new work; priority comes only from the tracker (`priority:*` labels); there is no manual reordering.
- **Grants** stay under the pool's `max_concurrent_runs` (the only cap, configured with the pool) and within its live capacity (the slots its connected runners advertise) and while the pool is available (not paused, `19-cloud.md`). There is no factory-wide or separate project cap. The one exception is a run a person waits on (planning, onboarding: a light workspace): its start and every resume take a slot at once, past the cap (`past_cap` on `record_run_slot`, and the runner's past-cap queue `past-cap-<pool>`) (a person's start is never held by a pool's pause). `start_next` holds a per-pool database lock (a Postgres advisory lock, safe with several API replicas) while it grants. A slot held by a run that ended, or that Temporal no longer shows running, is freed by the task sync pass. Nothing is kept in process memory.
- **A run in a long wait holds nothing (decided 29 Nov 2026).** Before the wait it pushes its branch, saves the agent session's file to the artifact store when the wait is inside a session (a question, a usage pause), and tears down its sandbox and workspace; on resume it prepares a fresh workspace from the remote branch and restores the session, so `--resume` keeps the agent's context. What a teardown would lose keeps the workspace through the wait instead: a push that failed, uncommitted changes in a clone (a session that asked or hit the limit before committing; never turned into a WIP commit on the task branch), a session file that could not be saved. It stays one run and one Temporal workflow, which costs nothing while it waits, however long. What the run waits on decides, not a setting: there is no `workspace.keep_while_waiting`.
- The pool's `max_concurrent_runs` counts the runs holding a slot only (built in #119; the teardown at a long wait in #236: `fact.sdk.long_waits`, the session saved by `save_session` and put back by `restore_session`), and the queue (`GET /api/v1/scheduler/preview`: the next starts in order, runs asking for a slot first, then the top ready tasks) is what the UI and `fact scheduler status` show.

**Seeing what the scheduler will do (M2-14).** `fact scheduler status` shows what `start_next` would do, from the task mirror and the runners' heartbeats without starting anything: each pool's slots held and its connected runners (machine id, slots, free slots, last seen, paused until), or why none takes a new run (none connected, or all paused), the runs asking for a slot (served first, oldest first), then the ready tasks in start order, and why each one waits (dependency, cap, failure cap, or no runner capacity). `GET /api/v1/pools` returns the same runners and hold. While any run is queued, running or waiting, the worker keeps a Windows PC from sleeping (`worker.keep_awake`, default true).

**Monitors: use what already exists.**

| Limit | Provided by |
| --- | --- |
| Max turns | The harness's own flag, such as `claude -p --max-turns` |
| Max time per step | Temporal activity timeout |
| Max cost | The factory compares each step's reported cost with the budgets above |
| Stalled process | Temporal heartbeat timeout; the activity is killed and retried |

No custom progress detection in v0. A tripped limit ends the step with a typed outcome, shows on its node, and lands in the Problems list. Defaults per step executor live in `fact.yaml`.
