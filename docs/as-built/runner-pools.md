# Runner pools

A runner pool as the factory sees it: its cap, the capacity its runners advertise, what pauses it, how a Claude
account's usage pauses it, and the halt that stops everything. The machines behind it are in [workers](workers.md) and
[runners](runners.md), their tokens in [runner credentials](runner-access.md).

## Pools

A pool belongs to one project and is keyed `<project>/<pool>` everywhere, so no pool serves two projects. A project
declares any number under `pools` in its `.fact/project.yaml`, and its runs use all of them, by priority ([choosing the
pool](scheduler.md#choosing-the-pool)). A project that declares none has one, `local`.

A project's pool gives its name, its `priority` (an integer, 0 by default, the highest first) and, if it has one, its
cap, `max_concurrent_runs`. Without it, its runners' free slots alone limit it, so a machine or a slot added is used
with no change to the repository. To move a project's work to another pool, change priorities; the next grants follow
them. A pool served by GitHub runners says `type: github` with its workflow, and must state its cap. How a machine runs
a pool, `docker` or `local`, is that runner's own setting, never the project's.

The API reads `.fact/project.yaml` from the project's home on GitHub, at most every 30 seconds. While it cannot be read,
the project keeps the pools it last declared, with its active runs counted there and its tasks held.

A project's admin reads its pools at `GET /pools/{project}`, a factory admin every pool at `GET /pools`. Each shows the
priority, the cap, slots held, pause, every runner with a token (connected or not) and the tokens no runner has used.

## Capacity

A pool takes a new task only while one of its connected runners has a free slot. The pool's cap applies as well, if it
has one ([slots](scheduler.md#slots)). A pool without a free slot, or at its cap, is passed over for the next one.

Every 30 seconds a runner sends `PUT /runner/heartbeat`. For each pool it serves, it says how it runs it, its machine's
slots and the free ones, whether other pools share them, the runs holding them, its fact version, how each harness the
machine runs signs in, and which secrets its project's harness values name that it lacks, never a value
([runners](runners.md)). The last two say [which runs the pool can take](scheduler.md#which-harnesses-a-run-needs). It
says nothing about usage.

### What a heartbeat is answered

The answer gives, for each pool the heartbeat names, its pause (`until`, null for one with no end) and its open runs
(`api/src/fact/api/runner_runs.py`): those on the machine, and those [paused](#a-paused-run) in the pool, on any machine
or none. Each has its task's short key, its id, its status or `paused`, and its stage's label. `fact runner status`
[prints them](runner-setup.md#each-pools-pause-and-runs).

The state comes from `paused_runs` and `current_stages`, the functions the runs list uses. A run paused in a pool is one
that has or last had its slot there, whichever pool's pause ends first. A restart that never had a pool is listed in the
one whose pause holds it.

A token reads only its own pools' runs: an id the runner sends of another pool's run is left out.

### What makes a runner take no run

A runner whose Docker is down advertises no free slot on a `docker` pool, with the reason as its hold. A runner unseen
for 2 minutes is gone, and one that says it stopped (`DELETE /runner/heartbeat`) at once.

A runner also advertises no free slot on a pool while its project's workflows do not run on it: still loading, failed to
load, or their workers stopped (`worker/src/fact/worker/serving_holds.py`). The reason is its hold, so the scheduler
waits, and `serving_state` says which of the three it is; [project problems](project-problems.md) has what each shows.
It heartbeats at once when its start is done. While it starts beside an older generation on an upgrade it holds nothing,
since that one still runs the projects.

Of the worker generations alive on one machine during an upgrade, only one advertises it: the newest whose heartbeat is
on disk (`worker/src/fact/worker/machine_generations.py`). An older generation sends no heartbeat, on its rounds or
after an agent step, and removes its heartbeat record, once a newer generation's record
(`<data_dir>/run/heartbeats/<generation>.json`) was written within the last 60 seconds. Should that record go stale, the
older one advertises again, before the API counts the machine gone.

Why: the API keeps one row per pool and machine, so every generation heartbeating under the same machine id made the row
flip between them. An older generation that refused a project kept holding the pool the newest served, and each counted
only its own runs.

Why the heartbeat record and not the newest generation record: a new generation's runner sends nothing until it is
through its start, which takes minutes. The older one keeps the machine connected until the new one's first heartbeat,
and the new one holds no pool while it starts, as above.

The advertising generation counts the whole machine. The workspaces each other recorded generation still holds
(`<data_dir>/run/slots/<generation>-<project>.<pool>.json`) take a slot from the free ones and are listed in `runs`
under their pool. A slot record of a generation that is gone (its record deleted) takes none. `fact runner status` reads
the newest heartbeat the API took, so it shows the same runs. A runner run from the source tree has no generation: it
always advertises and counts only its own.

A machine's first heartbeat on a pool, or its first after being gone, tells the open pages through `/stream`, so they
show the runner connect. So does a change of its `serving_state`.

Each start and each grant, a person's included, takes one slot from the runner with the most free ones, until that
runner's next heartbeat says again. The start of a chat [prepared](prepared-sessions.md#prepared-sessions) while its
person typed takes none: the runner's next heartbeat after its workspace claims a slot counts it. It takes one when its
pick's harness sends it to another pool than the prepared one. Two of the scheduler's starts in a row therefore never go
past what a runner offered.

A heartbeat fills the project's pools only when its pool's capacity comes back from none, when what the machine signs in
with changed, or when it is the first after [a hold ended by itself](scheduler.md#triggers). One that offers a slot a
granted run has not claimed yet would otherwise start another run.

A heartbeat between a start and the moment its workspace is prepared may offer that slot again. One run too many can
then start; it waits in Temporal for the runner's slot.

A run asking for its slot back needs a free one advertised too, and takes it, as a new task does. Why: the grant chooses
the pool, and a pool whose machines are full would only make the run wait there while another could take it.

A `github` pool has no runner waiting for work: each run dispatches its own job ([GitHub runners](github-runners.md)).
Its cap holds it, and so does having no long-lived runner connected on any of the project's pools, since the project's
workflows run on those.

## Pool pause

A pause stops the scheduler from starting new tasks in one pool, and makes the runs going on in it leave it at their
next step that needs the runner. The project's other pools take the work. A person's start works, on another connected
pool when there is one.

`pool_pauses` holds one row per pool: until when, the reason, who set it and when, and since when the pool has been
paused (`since`). A pool's pause is checked before its cap and its runners' capacity, and every pool before any
candidate, so the preview and `start_next` give the real reason.

`since` is kept while one pause follows another before it ended: moved later by a runner, or replaced by a person.
fact's own, for a [runner configuration error](#runner-configuration-errors), starts a new one. A pause set on a pool
whose last pause had ended starts a new `since`.

### What a pause holds

Before each step that needs the runner (an agent session, the checks, a script), a run holding its slot asks `GET
/runs/{id}/pool-hold` through the `read_pool_hold` control activity (`sdk/src/fact/sdk/pool_holds.py`). Held, it enters
a [long wait](run-lifecycle.md#long-waits): its slot given back, its work pushed, the session the step resumes saved,
its workspace torn down. It then asks for a slot again, and goes on in the first pool that can take it. A restart, which
holds no slot yet, asks the same before its first workspace. A check that fails is logged and the run goes on.

`start_next` never picks a paused pool for a run its pause holds (`fact.core.pool_choice.pick_for`). So the run waits
while no pool it may use can take it, any of its project's or the one it is kept to; when more than a free slot is
missing, it shows as [paused](#a-paused-run). Once a pause ends, the pool's next heartbeat calls `start_next`, which
grants it before any new task. The run prepares a fresh workspace and puts the session back, so the agent keeps its
context.

The pause holds every run in its pool but these two:

- a run a person started at or after the pause's `since`, which still takes an unpaused connected pool first when it
  asks for a slot, unless it is [kept to the pool](scheduler.md#a-run-kept-to-a-pool), whose pause then holds it;
- a run with a light workspace (planning, a gate's chat, a chat on results), which never asks, and gets its slot past
  the cap and the pause. One that is not a chat and raised a [runner configuration error](#runner-configuration-errors)
  asks for its slot as any run does.

A restart is held whenever it started: the run an upgrade, or the recovery of a lost run, starts in place of one it
stopped is the factory's start (`started_by` `scheduler`, trigger `restart`), as no person chose to spend. Its start
only [asks for its slot](scheduler.md#slots), so it prepares nothing until a pool takes it, and then goes on from its
branch with its PR and handoff note. Whoever restarts it looks up no pool: it sends `restart_of`, and the hold is read
from the run's own project.

A step that is running is never interrupted. Waiting for CI or a review and merging need no runner, so a held run still
sees CI's result and merges an approved change set. The `redescribe` and classify sessions before an auto-merge are
agent sessions, so they wait for the pause to end.

The hold check, the request and the grant are in Temporal's history and the run row, so a worker or API restart during
the pause loses nothing.

The run's status says `held:` with the pause's detail.

### A paused harness

A harness of a pool is paused apart from the pool, for its account's usage, and the pool goes on with the others.
Nothing writes such a pause yet: a runner still pauses the whole pool for its usage.

**What is paused** is a harness as it signs in, by its key (`fact.core.harness_needs.harness_key`): its name when it
uses the sign-ins fact ships, else its name and the secrets its value references. `claude-code`,
`claude-code:ANTHROPIC_API_KEY` and `claude-code:ZAI_API_KEY` are three. `HarnessOption.key` gives it from what a
version reported, and `key_of` (`worker/src/fact/worker/version_needs.py`) from a harness value.

`harness_pauses` holds one row per pool and key: until when, the reason, the label a person reads, who set it and when,
and since when it is paused, kept as a pool's `since` is (`api/src/fact/api/harness_pauses.py`).

**What it holds.** `fact.core.pool_choice.pause_for` is the one rule, used wherever a pause is read for a run: starts,
grants, runs past the cap, kept pools, comparisons, the preview, `run_hold` and `paused_runs`. A pool is paused for a
run by its own pause, else when one of the run's sessions has every harness the pool has for it paused. That lasts
until the earliest time that gives each session one, and its `since` is when a first session had none left. Whom it
spares is as for a [pool's pause](#what-a-pause-holds).

A run holding its slot is asked about its next session alone: `GET /runs/{id}/pool-hold` takes the harnesses that
session can use (`harnesses`, as JSON). Without them, from a step that runs no agent or an older worker, only the
pool's own pause holds it.

| `/pools/{project}/{pool}/harnesses/{key}/pause` | |
| --- | --- |
| `PUT` | a runner of the pool, with its pool token, until a time; it only moves the end later. A person gets 403 |
| `DELETE`, to resume | an admin of the project or a factory admin; audited (`pool.harness_resume`), then fills the project's pools |

The key is percent-encoded in the path. `GET /pools` lists each pool's (`harness_pauses`).

### A paused run

`paused_runs` (`api/src/fact/api/run_holds.py`) is the one place that decides which runs show as paused, and with what
cause and end (`RunPause`). It is worked out at each read and never stored: a pause that ends, or a machine that comes
back, needs no write to undo it. The runs list, the run's page, a task's shown state, the project counts and a runner's
heartbeat all read it, and their filters, counts and pages take its run ids into SQL. It reads only the open runs that
ask for a slot or hold one.

A run asking for a slot is paused by the first of these that is true. A pool can take it when it has a connected runner
and no pause that holds the run, even with no slot free:

1. no pool it may take can take it, and a pause holds it in at least one: the pause that ends first, so a pool with no
   runner never hides another's pause;
2. its project's [daily budget](#daily-budget) holds it;
3. no pool it may take has a connected runner.

When no pool has the harnesses it needs, it waits for those and is not paused for want of a runner. When harnesses alone
pause the pool for it, the cause names them (`RunPause.harnesses`).

A run holding its slot is paused when the machine of its latest step has no connected runner on its pool, and no other
runner of the pool lists the run as its own. Its step reads paused too, as it was going when the machine went. A
`github` pool's machine is its run's own job and sends no heartbeat, so such a run is never read as disconnected.

A run that waits for a person, a review or CI shows that wait, and one that only waits for a free slot shows as before.
What `GET /runs/{id}/pool-hold` answers a run is a different question, whether to stop before its next step, and depends
on none of this.

An older generation's worker cannot follow a grant to another pool: its run would prepare its workspace on the pool it
started on. The grant and the answer to `POST /runs/{id}/slot` changed shape for it, so `API_COMPAT` moved to 10 and an
upgrade across it is a [breaking one](upgrades.md).

### Daily budget

A project that sets `budget_usd_per_day` is held by the same mechanism, on all its pools, once it has spent it
(`core/src/fact/core/budget.py`, `api/src/fact/api/budgets.py`).

Its spend of the day is read from state on each read, never stored: the known costs of its runs' steps, an [estimated
one](harness-adapters.md#codexs-cost) included, by the step's end, since 00:00 UTC. A step that ran a model, an agent's
or a script's, with an unknown cost (NULL) adds nothing and is counted as unknown; one that ran none has no cost and is
not counted.

The budget is reached at the end of the step whose cost crossed it (`reached_at`). From then until the next 00:00 UTC:

- the project's ready tasks hold `budget`, so `start_next` starts none of them, and no background run either;
- `GET /runs/{id}/pool-hold` answers a hold with `held_by: daily_budget`, until the next 00:00 UTC, so a run going holds
  at its next runner step as for a pause;
- `start_next` grants no slot to a run the budget holds.

It spares the same runs as a pause: one a person started at or after `reached_at`, and a run with a light workspace. It
holds a restart, as a pause does. Another project, even on the same machine, is not affected: each project has its own
pools.

Nothing ticks at midnight: the project's first runner heartbeat after it calls `start_next`, which reads a new day,
whose spend starts at 0, and grants the held runs first.

An admin's **Lift for today** (`POST /projects/{project}/budget/lift`) sets `projects.budget_lifted_at`, which lifts the
hold for the rest of that UTC day, writes `project.budget_lift` to the audit log and fills the project's pools at once.
A lift from an earlier day lifts nothing.

For an admin, `GET /projects/{project}` carries the day's spend (`spend`: the budget, the spent amount, the unknown
steps, whether it holds and since when), which Settings shows under Daily budget.

### Who pauses

| | A runner of the pool | A person (an admin of the project, or a factory admin) |
| --- | --- | --- |
| `PUT /pools/{project}/{pool}/pause` | until a time, which is required | with no end; a time is refused (422) |
| Over a pause already there | only moves the end later | replaces it |
| `DELETE`, to resume | never | yes, a runner's pause too, then fills the project's pools |

A runner only moves the end later so that a stale one cannot reopen a pool. A draining older version, or a runner whose
window already reset, would otherwise shorten the pause. A call that changes nothing answers `changed: false`. No runner
shortens a pause without end, a person's or fact's own for a [runner configuration error](#runner-configuration-errors).

A member gets 403, someone who cannot read the project 404, and an unknown pool is 404. A person's pause and a resume
are in the audit log.

The first heartbeat of any of the pool's runners after a pause's end [fills the project's pools](scheduler.md#triggers).

A pause without end is stored as a flag, `no_end`, beside a time in the year 9999, and shown as `paused_until: null`.
Making the time nullable would be a breaking migration, and the far time keeps an older worker generation seeing the
pool paused.

### Runner configuration errors

A step that finds its machine not set up for its work raises a `RunnerConfigurationError`
(`sdk/src/fact/sdk/runner_configuration.py`). fact raises two of its own: `MissingSecretError` for a secret the machine
lacks, from a session that ended `credential_error` or a `Script` step whose command never started, and
`RefusedCredentialError` for a credential the provider refused, from such a session. A project's workflow raises the
class, or a subclass of its own, for anything else.

1. The run calls the `pause_misconfigured_pool` control activity, which sends `POST
   /runs/{id}/runner-configuration-error` with what the machine lacks, the machine and the step.
2. The API pauses the run's pool, the one its slot is in, with no end, `set_by` `fact`. The reason names the machine,
   what it lacks and the command that fixes it, never a value. The route takes no time and no pool: a runner can pause
   only its own run's pool, and cannot shorten or clear the pause.
3. The run enters a long wait: its session saved, its slot and workspace given back. It asks for a slot again, which it
   gets in the next of the project's pools that can take it, by [priority](scheduler.md#choosing-the-pool), or in the
   same one once a person resumed it.
4. What raised the error runs again: the session is resumed, or started again when none began; a step whose slot raised
   it runs again; an error raised in `steps()` itself runs `steps()` again from its start.

The run does not fail, so it counts toward no failure cap and its task is not held.

The pause replaces any other, a person's included, because its reason says what to fix. Its `since` is the time of the
error, so it also holds a run a person started during an earlier pause, which would meet the same error. A run a person
starts after it still goes, as past any pause.

The same reason again, from another run on the machine or a retry of the activity, records and notifies nothing more.

A chat is never held. The pool is paused, and its turn says the error to its person at once.

A pause that cannot be written is tried again every 10 minutes, so a run never meets the same error in a tight loop.

An error a workflow's code raised pauses the pool the same way, but its run ends instead of waiting: [workflow code
errors](run-lifecycle.md#workflow-code-errors). The call then carries the `file` and `line`, and the `home_sha` when the
file is the home's own, all kept on the pause, and the reason names them instead of the machine.

It is the project problem `pool_misconfigured`, stored as one notification ([project problems](project-problems.md)),
and a row of [`pool_audit_log`](database.md#pool-audit-entry).

## Usage watch

A runner pauses its own pools when its Claude or Codex account nears a limit, so part of the subscription is left to the
person (`worker/src/fact/worker/usage_watch.py`).

The factory stores no usage window and never reads, stores or hands out a Claude credential. Usage limits belong to the
account on the runner's machine, which the API may never see. Why: [Secrets come from the runner, fact stores
none](../adr/2026-12-03-secrets-come-from-the-runner-fact-stores-none.md).

### The reserve

A window is full when its use reaches 1 minus its reserve, or when the account is already refused. Each account has its
own reserve, `claude.reserve` and `codex.reserve` (`core/src/fact/core/usage_reserve.py`). By default `five_hour` is
0.10 and `weekly` 0.05 in both, and `codex.reserve.monthly`, for the 30-day window, 0.05, so the watch acts at 90% of a
five-hour window and 95% of a longer one. A full window of either account pauses every pool.

The watch reads the reserves from the settings as read last. A changed one wakes the heartbeat, whose round runs the
watch, in every runner process, a draining version's included (`runner_config.read_again`): it applies within seconds,
to the usage already seen too. A pause already written keeps its end. [`fact runner
configure`](runner-setup.md#joining-and-leaving-a-pool) sets them.

Only the windows the plan has are looked at, so a plan with weekly windows alone, Claude's or Codex's, is watched on
those. A window fact does not know has no reserve and counts as full at 100%. The agent step that reported it gets a
warning (`outputs.warning`) naming the provider, the window and its length (Claude Code gives no length, and the warning
says so).

Each provider has its own model of its windows, and says which field of its reserve holds each: Claude's by the name
Claude gives it (`claude_usage.py`), Codex's by its length (`codex_usage.py`). `SubscriptionUsage`
(`subscription_usage.py`) holds both side by side, so whose a window is never depends on its name.

The runner then pauses every pool it serves until the last full window resets, plus 90 seconds. The reason names each
full window and its use. It neither reads nor writes until that time, then forgets what it had seen.

A pause that could not be written to every pool is written again each round.

Runs going on finish inside the reserve.

### A refused session

A session the account refused (any harness ending `rate_limited`) hands the watch a `Refusal` with the limit's reset
when its harness gave it. The watch pauses every pool it serves until that reset plus 90 seconds, else for an hour, with
the reason `the account's usage limit refused a session`. It writes it even inside its own pause, which it only moves
later. A pause not written to every pool is written again each round. The run asks for a slot at once, and resumes the
session on another pool that can take it, else waits for the reset ([agent sessions](agent-sessions.md#usage)).

### Where the windows come from

- **From each agent step's stream**, always. Every runner process does this, a draining version's included, since older
  versions run much of the agent work while they drain. Codex's come from its session file ([harness
  adapters](harness-adapters.md#usage-windows)), and are kept apart from Claude's.
- **From the usage endpoint**, with `claude.usage_source: login` (the default is `stream`). Only the newest version's
  process reads it, at most every 5 minutes, with the machine's own Claude Code login.

`CLAUDE_CODE_OAUTH_TOKEN` cannot read the endpoint, so it is never used there. A refused read waits for `Retry-After`
but at least 5 minutes, else a wait doubled at each refusal, up to 1 hour.

With `stream`, a restarted runner knows nothing until its next agent step.

When the runner's shared secrets and those of every pool it serves have `ANTHROPIC_API_KEY` and no
`CLAUDE_CODE_OAUTH_TOKEN`, there is no Claude subscription to watch: the watch ignores Claude's windows, never reads the
endpoint, and writes no pause for a refused session. It still watches a Codex subscription, whose used up window pauses
the pools by itself.

A Codex session signed in with `CODEX_API_KEY` alone reports no window, so nothing of it is watched. There is no
endpoint read for Codex.

Runners that share a subscription each see its windows in their own steps, and each pauses its own pools.

These settings, and `worker.keep_awake`, are read on the runner's machine, never from the hosted factory's settings.

## Halting the factory

The kill switch stops everything new. A factory admin sets it with a reason at `/admin/danger-zone`, or with `PUT
/admin/halt` when the UI is down. `GET` reads it and `DELETE` releases it; each change is audited.

While it holds:

- `start_next` starts no task and grants no slot;
- every start is refused (409, naming the halt and its time), a person's, a restart's, a planning session's and a
  background run's included;
- a scheduled task's fire still marks it due;
- runs going on are not touched.

Releasing it fills every project's pools. Halting twice keeps the first halt's time, author and reason. It is one
database row, so it survives a restart, and every signed-in person sees it in a banner.

`POST /admin/runs/stop` stops every open run as Stop does one, with the reason in its handoff note. It answers which
runs took the stop and which Temporal refused. It halts nothing, so halt first.

## Keep awake

On Windows, a runner keeps its machine awake while a run of its pools' projects is queued, running or waiting
(`worker.keep_awake`, on by default). Elsewhere it does nothing.

It asks `GET /runner/active-runs` every 60 seconds and holds `SetThreadExecutionState(ES_CONTINUOUS |
ES_SYSTEM_REQUIRED)` while the count is above zero. An API out of reach keeps the state as it was, and stopping the
runner releases it.

It counts the projects' runs and not the workspaces this machine holds, which would let it sleep while a run of its pool
is still queued.

Windows ties the hold to the thread that asked for it. The watch therefore runs on the worker's event-loop thread, never
through `asyncio.to_thread` or an executor.
