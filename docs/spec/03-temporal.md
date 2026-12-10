# Decision: Temporal as the engine

Use Temporal with the Python SDK. Workflows are Python code, one or more per project. Every agent call, shell command and API call is an activity.

**Why it fits**

- Durable state, retries, timeouts, timers and waiting for a human (signals and updates) come built in, so loops like "implement until tests pass, max 3" are ordinary code.
- Code, agents and persistent data mix naturally: a workflow is a Python function, and activities can do anything.
- It runs locally as one process: `temporal server start-dev --db-filename temporal.db` persists to SQLite and serves the Web UI on port 8233.
- Temporal's docs list a plugin for driving Claude Code agents from workflows through the Claude Agent SDK, so the ecosystem already covers our main harness.

**Trade-offs and how we handle them**

| Risk | What it means for us | Mitigation |
| --- | --- | --- |
| Determinism | Workflow code is replayed, so it cannot do I/O, read the clock or use randomness directly | Keep workflow code thin; all side effects live in activities; replay tests in CI |
| Constant change vs runs in flight | Changing a workflow can break runs that started on the old code | Pinned only: a run always finishes on the version it started on, with no upgrades in flight. To move a run to new code, stop it and restart it. Old worker versions keep running until their runs end. |
| History size limits | 2 MB per payload, 50 MB or 51,200 events per run history | Never put logs, transcripts or diffs in payloads; store them in object storage, keep only their links in the factory DB, and pass those links. Long planning sessions use continue-as-new |
| One more process to run | Temporal server beside the API and worker | One `dev` command starts all three |

**Alternatives considered**: Restate, DBOS, Hatchet and Inngest are lighter options. DBOS is worth remembering because it keeps state in Postgres, which would sit well with Supabase. We pick Temporal for maturity, its Python SDK, its Web UI and the Claude Agent SDK integration.

**Internal conventions (v0 decisions)**

- Gates are Temporal **updates**: the UI or the MCP server sends approve or reject with a note, and gets an error back if the gate is no longer open.
- Steering is a **signal** (`instruct`): "add this instruction" reaches the agent session running now as a new user message at the earliest point its harness allows, without discarding its work, and is otherwise added to the next agent session's context (revised 10 Dec 2026, `docs/decisions/2026-12/10-1800-steering-reaches-the-running-session.md`; it was queued for the next session only). Nothing is interrupted: Claude Code takes the message in its stream-json input after the tool calls in flight finish, or as the turn that follows. The workflow keeps each instruction in its state; an activity hands it to the session on the run's runner, the session's events file is the proof it was taken, and the step's end settles the rest from that file, so a worker restart neither loses nor repeats one. The `status` query shows each as queued or delivered.
- Status is a **query**: current stage, attempt and pending gate, for the UI and the MCP server.
- Every step ends with a typed outcome: `passed`, `failed_checks`, `failed_error`, `needs_human`, `over_budget`, `stopped_by_monitor`, or `stopped` (an agent step the usage limit refused is a `failed_error` like any other). A step whose activity is cancelled by a person's Stop ends `stopped` (`fact.worker.cancellation`, from Temporal's `cancellation_details()`) and its log says so; any other cancellation (the worker shutting down, a timeout, a pause, a reset) is a `failed_error` whose log names the cause. Workflows branch on these outcomes, never on parsed agent text.
- Every run has one `run_id` carried on every log line, event and telemetry record.
- Temporal runs project workflows (the factory project's included: they are a project's, `06-workflow-authoring.md`), plus one factory workflow: `fire_schedule`, which a scheduled task's Temporal Schedule starts at each fire and whose one control activity tells the API the task is due (`12-integrations.md`, Scheduled tasks; decided 30 Nov 2026). It holds no state, is unversioned so the current control worker runs it and no upgrade drains it, and never starts a project workflow itself. Picking up work is not a Temporal workflow, and nothing ticks: `start_next` (`08-planning.md`) is one function in the API, called on events (a webhook, a run ending or releasing its slot, a run asking for a slot, a pool's capacity coming back, a person's action, the end of a task sync pass). It is a query on the task mirror plus a re-read of the candidate, so durability buys it nothing, while a workflow per call would fill Temporal's history. The task sync job is not a Temporal workflow either: a time-boxed process a cron starts (`12-integrations.md`). Both touch Temporal only to start or signal a project workflow.
