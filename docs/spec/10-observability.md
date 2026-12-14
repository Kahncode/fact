# Observability

Every step attempt writes one row with its timing, tokens and cost, plus a log file and a transcript; the UI reads these, and Temporal history is only for debugging the engine.

**How data flows**

1. A step activity reports to the factory API when it starts and ends (one `steps` row per attempt: a short `name` telling apart steps that share a stage, such as the check `lint` or `test` in `checks`, or the prompt `implement` or `fix_checks`; timings, tokens, cost, outcome, inputs, outputs). `inputs` is what the attempt received, recorded at its start, whole and structured (`fact.worker.step_inputs`): an agent step's context values, whole as the agent got them (a context fact had to cut first, such as a fix session's failure context over 32 KB, carries the cut's notice, `fact.core.payload_text.cut_text`, and is listed in `warnings`, shown in the step's log and at the top of its panel), harness, model, prompt name and template, its resumed session if any, and `prompt_artifact`; a Script step's `argv`, `repo` and `input` (its `FACT_INPUT`; over 64 KiB, `input_artifact` instead); a check's name, repository and commands; a gate's stage and details; the workspace's task and repositories, a push's branch, a CI wait's PR and head. Nothing else about a step goes in the database.
2. Its log and agent transcript are files in the artifact store at `runs/<run>/<step>/<attempt>/`: `output.log`, `transcript.jsonl`, what the step received too large for its row (an agent step's rendered prompt `prompt.md`, named by `inputs.prompt_artifact`; a Script step's `input.json` only when over 64 KiB) and other artifacts such as diffs; the row keeps only their keys. The handoff note a run leaves at its end is stored per run, at `runs/<run>/handoff.md`.
3. **Live (decided 26 Nov 2026, M4):** while the step runs, the worker sends new log and transcript text to the API about once a second; the API appends it to those artifact files and pushes it to open log panels over SSE. The upload at step end stays as a final reconcile. Built (#21): the append, `PATCH /api/v1/artifacts/<key>?offset=N` (idempotent at an offset already written, 409 past the end), and each file's current size (`HEAD`, `Content-Length`; a reader resumes with `Range: bytes=<size>-`). Since #112 the runner no longer appends through the API: it re-uploads each file whole through a presigned URL (S3 has no append), at most every second and paced by its size, and the stream polls the store every second when it is S3; `PATCH` stays on the local store only. The SSE push is built (#22): `GET /api/v1/steps/<id>/output/<log|transcript>/stream?offset=N` (`fact.api.routers.stream`) sends the file from the offset, then each appended chunk, and `end` once the step has ended and the file is complete. An interactive turn (an agent step with a person's message) goes faster (#961): its runner reads the harness's events every 100 ms instead of 2 s and pushes the events file after each read that added lines, not on the 1 s upload tick, then tells the API it did (`POST /api/v1/artifact-writes`), which wakes the streams reading it at once on S3 as on the local store; the page renders each batch as it arrives. Its step logs how long the first text delta took from the harness to the API. Other steps keep the 2 s read and 1 s upload.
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
| Interactive turn timings | step attempt (an interactive turn's agent step) | How the turn's agent started (`warm`: its live process reused, `cold_start`: a new session, `cold_resume`: a resumed draft or a restarted live process) and each phase from the person's message in milliseconds: slot wait, workspace (its container's start within it on `docker`), session restore, agent start, request to first token, model, checkpoint, total; only the phases that applied. Stored as the step's `outputs.timings`, shown in the step panel's details, and logged as one `interactive_turn_timing` event per turn with the run, project and workflow, to aggregate against the targets of `16-decisions.md`, Interactive sessions resume fast |
| Attempts and loops | step, run | e.g. implement ran 3 times before tests passed |
| Runtime versions | agent step | The harness CLI version and the model the provider served, as the harness reports them, beside what the code asked for; marked on charts where they change (`21-experiments-and-benchmarks.md`) |
| Scores | run | Named numbers scorers write about a finished run, table `run_scores` (`21-experiments-and-benchmarks.md`) |
| Human touches | run | Gate answers, extra instructions, manual commits; the metric Warp tracks |
| Outcome | run | Generic, whatever the workflow: succeeded, nothing_to_do (succeeded with nothing to do: no output, or only the tasks its follow-ups filed after an agent answered `nothing_to_do`), failed, needs_human (gave up, such as an exhausted checks loop), stopped (a person stopped the run). The change set's open, merged and closed are states of its output, not outcomes |
| Outputs | run | What the run produced, recorded by its steps: a change set and its state, tasks created, a deployment and its URL, and so on. Built: table `run_outputs`, `PUT /api/v1/runs/{id}/outputs/{key}`, `GET /api/v1/runs/{id}/outputs` and `GET /api/v1/runs/{id}/outputs/{key}`, shown by the UI's Runs page and run page; the types are a change set, a deployment, tasks, a planning session's proposal and an onboarded project (`OutputType`) |

**Retention (decided 13 Dec 2026).** Logs, transcripts, saved agent sessions and other artifacts are kept forever, like rows: Supabase Storage costs little at fact's size, and Insights, the public view and handoff notes read them. Revisit when storage costs show; the choice then is a daily cleanup of the artifacts of runs ended more than a set number of days ago (rows, steps and costs stay), not a project setting. What fact keeps elsewhere has its own: Temporal keeps closed workflows 14 days (`19-cloud.md`), Sentry and PostHog their plans' retention.

### Capacity and monitors

Every job runs on a runner pool with its own concurrency cap. Budgets and a pool's pause decide whether a queued job may start.

**Runner pools.** A pool is a place where runs execute: your PC (clones or local containers), GitHub-hosted runners, Daytona, and so on. Each run gets one runner from its pool, an environment holding its workspace where all its workspace steps execute, disposed of when the run ends. A pool has one cap, `max_concurrent_runs`, set where the project configures its pool (`runner_pool` in `.fact/project.yaml`); the scheduler starts no run on a full pool, so extra work shows as Queued. Task queues only route a run's steps to its runner; they cap nothing. A project picks its pool; v0 has one pool, your PC (`local`). There is no factory-wide or separate project cap.

| Cap | Scope | When reached |
| --- | --- | --- |
| Concurrent runs | Per runner pool (the pool's `max_concurrent_runs`, declared with the pool in its project's `.fact/project.yaml`: a pool serves its one project, across every machine of the pool) | The cap counts concurrent runs only (queued or running, `05-domain-model.md`): a run waiting on a person holds no slot, and a run resuming from a wait queues for a slot like a start, never going over a cap. The scheduler starts no new run until a slot is free. Built (#119): `max_concurrent_runs` (default 2) counts the runs holding a slot (`runs.holds_slot`); a run gives its slot back before a gate, a question, a review wait or a usage pause, though it keeps its workspace through the wait until #236, and asks for one again (`wants_slot`) when it has compute to do; a run started by hand with Run now is not held back |
| Failed runs in a row (M2-14) | Per task | The scheduler retries a task whose runs failed until `concurrency.max_failed_runs` (default 3) failed in a row, counted back to the latest run a person started; then it holds the task until Run now starts it by hand. On an issue (issue 73) each hold is the `fact:needs-human` label with a `task_held` notification: the run ends needs a person, stopped, PR open or closed add it, and the run end that reaches the failure cap adds it once; removing the label releases the issue (`08-planning.md`, The label is the hold) |
| Budget (USD) | Per project in USD per day (a project setting), optional per-run cap; Claude Code spend read from its own usage reporting | Alerts at 50% and 80%; at 100% new steps wait and you are notified |
| Pool pause (2 Dec 2026) | Per runner pool | A pool can be paused until a time (`19-cloud.md`, A runner pool can be paused): the runner that holds a harness account writes it when a Claude window reaches the share left to the person (`claude.reserve`: 90% of the five-hour window, 95% of the weekly ones by default), until that window's reset plus 90 s, and a person can set or clear one through the API. The scheduler starts no new task in an unavailable pool; runs already going, slot grants, polling and a person's start are untouched. The factory stores no usage windows. A step the account refuses fails like any failed step: no run-level wait and no `usage_wait` notification. With `ANTHROPIC_API_KEY` (API billing) nothing is read |

**Run queue (M5.3; revised 28 Nov 2026).** The queue is a query, not a table: there are no stored entries to keep in step with the tasks.

- **A slot covers compute, not the whole run.** A run holds a slot from its grant until it enters a long wait: a gate, a question, a review, a usage reset. Before the wait it releases the slot; when the wait ends with work to do (a gate answered, changes requested, the reset passed) it marks itself `wants_slot` (on its run row) and waits for the `slot_granted` signal. Waiting for CI is not a long wait (decided 29 Nov 2026): it takes minutes and a red CI needs the workspace at once, so the run keeps its slot and its workspace through it. Work that needs no compute (a merge once CI is green) takes no slot. A run started by hand takes a slot like any other.
- **Order:** `start_next(pool)` (`08-planning.md`) grants the pool's `wants_slot` runs first, oldest first, then picks a new task from the task mirror by effective priority, issue number and id. A run already under way always goes before new work; priority comes only from the tracker (`priority:*` labels); there is no manual reordering.
- **Grants** stay under the pool's `max_concurrent_runs` (the only cap, configured with the pool) and within its live capacity (the slots its connected runners advertise) and while the pool is available (not paused, `19-cloud.md`). There is no factory-wide or separate project cap. The one exception is a run a person waits on (planning, onboarding: a light workspace): its start and every resume take a slot at once, past the cap (`past_cap` on `record_run_slot`, and the runner's past-cap queue `past-cap-<project>.<pool>`) (a person's start is never held by a pool's pause). `start_next` holds a per-pool database lock (a Postgres advisory lock, safe with several API replicas) while it grants. A slot held by a run that ended, or that Temporal no longer shows running, is freed by the task sync pass. Nothing is kept in process memory.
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

### Errors, monitors and alerts (decided 13 Dec 2026)

fact's own bugs go to **Sentry** (EU data region), so the errors weeks of unreviewed code cause are seen and become work; logs stay structlog JSON in Railway's logs. Sentry is where errors are grouped (one *issue* per distinct bug), searched and traced; nothing in fact reads it but the weekly error report (below).

**What reports, and what is an error.** An error is an exception fact's own code did not expect: a fact bug. A step's typed outcome is never one (a red check, an agent that failed or was refused, a script exiting 1, a merge conflict, a push refused): those show on the run. Each process initialises the Sentry SDK at start when a DSN is configured, and sends nothing without one (dev, self-hosted factories, tests):

| Source | What it reports |
| --- | --- |
| `api` | Unhandled exceptions in a request (the ones `unhandled_exception_handler` answers 500), each with its request id; events logged at `error` with an exception |
| `control-worker`, `sync` | Exceptions escaping an activity, a workflow task or a pass, and `error` logs with an exception |
| Runners (`fact runner`, on users' machines) | The same for fact's runner code only: an activity exception whose innermost in-app frame is a `fact.*` module and that is not a typed step outcome. Never anything of the project's code, its commands or its agents |
| Web UI | Uncaught errors and unhandled rejections; API calls that failed with a 5xx or a network error (a 4xx is a refusal the page shows, not a bug), each with the response's `X-Request-ID` |

Every event carries the environment, the release (fact's version and SHA), and, where they apply, `run_id`, `request_id`, the project and the workflow, as tags (`bind_run` already binds them for logs). The UI's source maps are uploaded at the deploy, so its stack traces read as source.

**What is sent, and what never is.** No local variables, no request or response bodies, no cookies or headers, no user emails (`send_default_pii` off): an event is the exception's type, its message, its stack trace and the tags above, plus the breadcrumbs of the log lines before it. Every message and breadcrumb passes the process's secret scrubber (`fact.core.secrets.scrub_held`, over the secrets that process holds) before it leaves. An exception message may still name a task or a file; that is accepted, as it is what makes the bug fixable, and the app's privacy notice names Sentry as a processor.

**Runners report by default, and their owner can turn it off.** A runner reads the DSN from the API (below), so it reports to the factory it serves; the runner home's `fact.yaml` setting `sentry.report_errors: false` (runner-local, like `claude.*`) turns it off, and `fact runner status` says whether it is on.

**Configuration.** Factory settings `sentry.dsn`, `sentry.environment` and `sentry.traces_sample_rate`, and `posthog.api_key` and `posthog.host` (below); `GET /api/v1/version` (public, read every minute by runners and once by the UI) answers them as `telemetry` (`sentry_dsn`, `sentry_environment`, `posthog_api_key`, `posthog_host`; each null when unset): a DSN and a PostHog project key are public by design, and one answer configures the UI and every runner of the environment.

**Tracing: light first.** The API's requests are traced at `sentry.traces_sample_rate` (0.1 hosted), and the workers' activities are spans through a Temporal interceptor, tagged with `run_id`. A trace following one run from the UI through its workflow to the runner waits until the errors are under control.

**Monitors: the services are up.** Sentry checks what a person must hear about at once, and that is the only thing that alerts:

| Monitor | Checks | Down when |
| --- | --- | --- |
| Uptime: `api` | `GET /health` on the API's public URL | It fails or times out (Sentry retries before alerting) |
| Cron: `sync` | Each task sync pass checks in at its start and end (`in_progress`, then `ok` or `error`) | A pass errors, or none started for 10 minutes |
| Cron: `control-worker` | A check-in every 5 minutes, sent only after a call to Temporal succeeded, so it also tells that `temporal` answers | No check-in for 15 minutes |

The cron monitors are declared by the code that checks in (the SDK's monitor config, upserted), so no one creates them by hand; the uptime monitor and the alert rules are set up once in Sentry (`docs/deploy.md`). Runners have no monitor: a pool with no runner connected is already its project's problem, in the Inbox (`11-ui-and-notifications.md`, Project problems).

**Alerts: services down only, by email.** An alert is a message pushed to a person with the UI closed. Only a monitor going down (and up again) alerts, through Sentry's email; a new error, a regression or a spike never does, so nobody is spammed. Bugs reach people as work instead:

**The weekly error report.** fact's own project has a scheduled task, the error report (`.fact/schedules/`, weekly), run unattended like the other reports: a step reads, with a read-only Sentry token from the runner's environment (`SENTRY_READ_TOKEN`; the agent never holds it), the issues new or growing over the last week in production, and an agent, reading them as untrusted data (`untrusted_block`: an exception message can carry text an outsider sent), groups them by cause, reads the code, checks the open tasks so as not to file a bug twice, and files one `fact:idea` per real bug (its Sentry link, its counts, first and last seen, and where in the code it fails), each a `task_filed` in the Inbox. An error that is not a bug (an expected failure logged as an error) is filed too, as a task to log it lower, since its noise hides the real ones. A week with nothing new files nothing and ends `succeeded`.

### Product analytics (decided 13 Dec 2026)

**PostHog** (EU cloud) measures how people use fact, to see where they stop and what keeps them: the funnel from New project to the first merged change set, time to answer in the Inbox, and retention against what their runs did (people whose projects had many failed runs early, say). Nothing is sent without `posthog.api_key`, so dev and self-hosted factories send nothing.

**Mostly from the backend.** Product events are captured by the API, where the facts happen, after the transaction that records them commits (one helper, `fact.api.analytics.capture`; best effort, never failing the request): complete, not lost to ad blockers, and joined to people. Each event's person is the signed-in user by fact's user id (never an email), and its group is the project (PostHog group analytics); work the scheduler starts has the project and no person. Properties are ids, enums, counts and durations only: never a title, body, message, path or code.

| Event | Properties |
| --- | --- |
| `project_registered`, `project_activated` | Onboarding choices |
| `run_started` | Trigger (`scheduler`, `manual`, `plan`, ...), workflow, pool type |
| `run_ended` | Outcome, workflow, machine and wall time, cost bucket, steps, attempts, the change set's `merge_review` |
| `gate_answered` | The need (`action`, `instruction`), the answer, time open |
| `inbox_item_resolved` | Notification type, how (answered, read, by itself), time open |
| `task_marked_ready`, `task_dropped`, `task_released` | Time since the task was created |
| `chat_message_sent`, `plan_committed` | Turns, tasks created |
| `change_set_merged` | How it merged (`merge_review`), time from the run's start |

This table is the catalog: an event not in it is not sent, so adding one is a change to this section.

**The UI** sends only pageviews, by route template (`/projects/:project/runs/:run`: no project, task or run name leaves the browser), with the same person; no autocapture and no session replay. A signed-out viewer of a public project is counted without cookies (PostHog's cookieless mode). The site keeps no analytics (`20-site.md`, its privacy page). The app's privacy notice says what is collected and names PostHog and Sentry.
