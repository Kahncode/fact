# Runner credentials

The credentials a runner and a run use: pool tokens, run tokens, narrowed GitHub tokens, Temporal JWTs, and the exchange
a GitHub runners job makes. How people and the factory's own processes sign in is in [Auth](auth.md).

A runner holds its pool tokens and nothing of the factory's: no GitHub App key, no service token, no Temporal admin
credential. It refuses to start while its settings or environment hold the App key or the service token. `fact dev`
starts its runner without them.

Why: a runner hosts its projects' workflow code, and a machine holding the service token could do anything the factory
can. See [Project code never runs in the factory](../adr/2026-12-04-project-code-never-runs-in-the-factory.md).

Tokens and JWTs never go in a Temporal payload or a log.

## Pool tokens

A pool token (`fact_pool_...`) is the long-lived key of one runner for one pool, `<project>/<pool>`. It is random, shown
once when it is created, and stored only as its SHA-256.

A project's admins create and revoke the tokens of its pools in Settings. The routes are `POST
/api/v1/pools/{project}/{pool}/tokens` and `DELETE .../tokens/{id}`. `PATCH .../tokens/{id}` renames one: a token's name
is its runner's and is checked nowhere, so the token keeps working.

A token is made only for a pool the project declares, 404 otherwise. An onboarding project declares none yet: its runner
is connected once it is live.

The first heartbeat binds a token to that machine. From then on a call with it from another machine id is 403, saying to
connect that machine with a token of its own. Two machines racing on one token bind it once.

Every call with a pool token names the machine in `X-Fact-Machine-Id`, 400 without it.

A runner serving several pools sends one token as Bearer and the others, comma-separated, in `X-Fact-Pool-Tokens`, at
most 50 in all. An unknown token refuses the whole call (401), and so does one bound to another machine (403).

A revoked token refuses its own pool alone, from the next call. The call goes on with its valid tokens' pools, whichever
token is the Bearer one, and the answer names the pools of the revoked ones in `X-Fact-Revoked-Pools`, comma-separated.
With every token revoked, it is a 401 that names them too. The heartbeat leaves those pools out of what it records. Why:
a runner serves several projects, and one of them removing it must not cut it off from the others.

The runner then removes each pool named from its home ([setting up a
runner](runner-setup.md#a-pool-whose-token-is-revoked)). A revoked token's row stays, so the API can still name its
pool.

Revoking also forgets its runner's heartbeat on the pool. Deleting a project revokes every token of its pools and
deletes their heartbeats, so a project created again under its name never takes the old project's runners.

A runner gives up its own token with `DELETE /api/v1/runner/token`, which `fact runner leave` and `uninstall` call. It
revokes the Bearer token of the call and no other: with that one revoked already it revokes nothing, and answers 404
beside a valid token, 401 without one.

`last_used_at` moves when the token is looked up, which a cached token is at most once every 24 hours (below).

`GET /api/v1/pools/{project}` and `GET /api/v1/pools` list the pools with their tokens, runners and pause, never a
token's value ([runner pools](runner-pools.md)).

A runner sends every one of its pool tokens with every request, so the API keeps a valid one for 24 hours
(`pool_tokens.SeenTokens`, per machine id) instead of looking it up each time. Revoking, binding and deleting a project
through its routes drop what they change at once, and a lookup going on meanwhile is not kept.

Why: those lookups were about a quarter of the hosted database's statements. A token changed any other way (another API
process, the database) can pass for up to 24 hours, which is accepted: runners are machines the person controls.

## What a pool token reaches

A pool token passes only `runner` routes, plus its own pool's pause. It reaches every run of its pools' projects,
whichever pool the run is on: any other project's run, step or artifact is 403 (`api/src/fact/api/auth/scope.py`).

Why the project and not the pool: a run changes pool at each slot it is given ([choosing the
pool](scheduler.md#choosing-the-pool)), and a runner of the project serves the workflows of all its runs. The check
compares the token's project with the run's, so changing the project's pools during a run refuses no runner.

A built-in run, as a gate's chat is, is its project's own run, so its project's tokens reach it like any other.

Some routes are about the pools a runner serves: its projects, active runs, ended runs, versions in use, heartbeat,
notifications, refusals, Temporal JWT and its own token. Only pool tokens pass them (`runner(pool=True)`); the factory's
own credential serves no pool and gets 403.

`GET /api/v1/runner/projects` lists the projects that own the runner's pools. Each has its `status`. An `onboarding`
project is listed so `fact runner join` takes its pool's token while it is set up; the runner loads it once it is
active. A [quiet project](scheduler.md#a-quiet-project) is left out 15 minutes after its last run ended, so its runners
stop serving it, unless `include_quiet` is set: `fact runner join` checks its token there.

`GET /api/v1/runner/active-runs` counts the runs queued, running or waiting of those projects, for the runner's
keep-awake. Why all of them rather than the runs it holds: a machine must not sleep with a run of its pool still queued.

`POST /api/v1/runner/ended-runs` takes the ids of the runs the runner holds a workspace of, and names those of its pools
that have ended, with when and the API's time, so it removes their workspaces after 7 days ([the factory
CLI](factory-cli.md), What a runner removes by itself). Another pool's run, an unknown one or one still open is left
out, never refused: the runner keeps what the answer does not name. Why ids it sends rather than a list of its pools'
ended runs: the answer stays as small as its disk, whatever the factory's history.

`POST /api/v1/runner/versions-in-use` takes worker deployment versions (deployment and build id, 32 at a time) and names
those that still need a worker: current, ramping, draining, or with an open workflow pinned to it
([Upgrades](upgrades.md), When a generation stops). The API asks Temporal, for the registered projects of the runner's
pools, their `builtin-<project>` deployments included. A version of any other project is never asked about and never
named, so the answer is the same whether it exists or not. While Temporal cannot tell, it answers 503 and the runner
stops nothing. Why the API asks rather than the runner: see Temporal, below; a runner's Temporal rights do not grow for
it.

No route gives a runner a pool's settings: it serves the pools its own settings name, each as they say
([runners](runners.md)).

`POST /api/v1/tasks/{key}/fire` says that a scheduled task of the runner's projects is due ([internal
tasks](internal-tasks.md#firing)); any other project's task is 403.

`POST /api/v1/runner/upgrade/served` says which version of fact the runner serves, and the API then moves on the upgrade
of its pools' projects alone ([upgrades](upgrades.md#restarting-the-runs-left-behind)).

A pool token writes no task otherwise, and records a notification only through `/runner/notifications`.

## Run tokens

A run token (`fact_run_...`) is a `runner` credential for one run. It passes only the routes that check the run
(`runner(run=True)`), for that run alone; another run is 403.

It is valid while its run is active and for 30 minutes after the run ends, and at most 6 hours. Why the 30 minutes: the
bookkeeping of the run's end, such as the task report and the notification, still has to get through.

`POST /api/v1/runner/runs/{run_id}/run-token` issues one for a run's control activities. The caller names the project
and the workflow id it acts for:

- 404 for an unknown run;
- 403 for another project's run, or another workflow id than the run's;
- 409 once the run ended more than 30 minutes ago.

Within its own run, the token records steps, outputs, messages and artifacts, asks for a slot, updates the run and asks
for GitHub tokens.

Some of its routes reach a little wider, never outside the run's project:

- `POST /api/v1/notifications` takes notifications about its own run only, a key already used by another run's included;
- the task writes (`POST /api/v1/tasks/{key}/labels`, `/close`, `/hydrate`) take the project's internal tasks and the
  issues of its task repository;
- `POST /api/v1/projects/{project}/tasks/{key}/plan-ending` takes the task the token's own planning run is about, or one
  its stored proposal [closes](planning.md#closing-tasks). For a gate's chat that is the gated run's task, and the route
  may answer that run's gate or stop the run ([planning](planning.md#what-becomes-of-the-sessions-task));
- `GET /api/v1/projects/{project}/open-tasks` and `/started-tasks` take its own project;
- `GET /api/v1/runner/runs/{run_id}/results` and `/results/transcripts/{step_id}` give a [chat on
  results](gate-and-results-chats.md#a-chat-on-results) its subject's newest runs and the end of their agent
  transcripts; 404 for any other run;
- `PUT /api/v1/runs/{run_id}/scores` takes any run of its project, ended or not, since a scoring run scores others. The
  token's run is recorded as the scoring run.

A dry run's token writes no task. No run token passes `POST /api/v1/tasks/{key}/fire`, which takes a pool token.

## A chat's token

`POST /api/v1/runner/runs/{run_id}/chat-token` answers the [token a chat's agent uses fact
with](chat-access.md#a-chats-token), for the person the runner names: the one whose message the turn answers.

- 403 for a runner that does not serve the run's pool, for the factory's own credential, and for a person who wrote
  nothing in the chat;
- 409 for a run that is no open chat, and on a factory without accounts.

It checks the run's pool and not only its project, unlike the other routes. Why: the token is a person's, and only the
runner whose agent answers them needs it. A run token passes for its own run when a GitHub runners job runs it.

Who wrote is what the API recorded itself: who started the run, or a `chat_writers` row added before the workflow gets
the message. Why not the conversation: the runner writes it, so it could name anyone.

## GitHub tokens for a run

`POST /api/v1/runner/runs/{run_id}/github-token` mints an installation token that reaches only the repositories the
request names. The App's key stays with the API.

| Access | Permissions | Used by |
| --- | --- | --- |
| `read` | `contents: read` | a run's commands |
| `write` | `contents` and `workflows: write` | the push alone |
| `control` | `contents: read`; `pull_requests` and `issues: write`; `checks`, `statuses` and `actions: read` | a run's control activities |
| `merge` | `control` plus `contents` and `workflows: write` | merging a PR |
| `rerun` | `control` plus `actions: write` | re-running a PR's failed Actions jobs (`rerun_ci`) |

`workflows` comes with `contents: write` because GitHub refuses an App's push that touches `.github/workflows/` without
it.

Each named repository must be listed by the project's config and
[confirmed](projects.md#a-repository-is-confirmed-once), 403 otherwise. `control` and `merge` may also name the
project's task repository, once confirmed. A project on a local checkout is not filtered.

When a project's `.fact/project.yaml` is missing or invalid, its [built-in](builtin-workflows.md) runs get tokens for
its home alone. The home is already registered, so it needs no config to trust. The project's other runs get 503, and so
does any run when GitHub cannot be read: the runner tries again.

The runner names the repositories so that a token is never wider than the command needs.

The answer is 403 for another project's run, or for a permission the App's installation lacks (GitHub refuses the token
with a 422, such as `actions: write` for `rerun`), 409 once the run has ended, and 503 while the API has no App.
`control` and `merge` are still minted within 30 minutes of the run's end; a push token never is.

A dry run gets no token, except `read` for its runner's pool token, which refreshes the repository cache. So nothing of
a dry run can push, comment or merge even if a step ignores dry mode.

A `write` token is minted fresh for each push and revoked when the push ends ([pushes](pushes.md)). The other tokens are
reused until 5 minutes before they expire.

`GET /api/v1/runner/github-identity` gives the App's bot user, the author of a runner's commits.

`POST /api/v1/runner/projects/{project}/base-token` mints a `contents: read` token for the project's home or the
repository it extends. It is refused (403) unless the App reaches that repository through the installation of the home's
own account, so a project never reads another account's private repository through fact, or when GitHub refuses to mint
it for good. A rate limit or an outage is a 502, which the runner tries again.

The runner asks for it only after GitHub refused git without one. A public repository needs none.

## A project's control activities use the project's credentials

A project's control activities run on its runners, each with the credentials of the run it acts for: that run's run
token for the API, and `control` or `merge` tokens for GitHub. A workflow that lies about its run id gets nothing, since
the API checks the project and the workflow id.

How the worker picks the acting run and keeps its tokens is in [workers](workers.md#credentials-of-a-control-activity).

## Temporal

Each project's runs live in a Temporal namespace of their own, `fact-<project>`. The Temporal Schedules of its scheduled
tasks and the `fire_schedule` workflow they start live there too. Nothing of fact's runs in the namespace a process
connects with (`temporal.namespace`).

A run's namespace is not stored: it follows from the run's project.

The API registers the namespace with the project, again at its activation, at each API start for every active project
(`register_active`, tried again for about 80 s beside the start), and whenever it issues a JWT to a runner of the
project's pools. A process that serves the project without a JWT registers it too
([workers](workers.md#connection-and-namespaces)).

Registering is idempotent and uses the factory's retention (`temporal.retention_days`), so an emptied Temporal gets its
namespaces back. The API's is best effort, since Temporal may be down while the API is up.

Deleting a project deletes its namespace.

### Temporal JWTs

With `temporal.jwt` on, a runner connects with a JWT from `POST /api/v1/runner/temporal-token`, signed RS256 with
`FACT_TEMPORAL_JWT_KEY`. The API answers 503 without that key.

The JWT carries `<namespace>:worker` for each project whose pool the caller's tokens serve, and nothing else: a runner
of project A cannot poll project B's queues (built-in workflows run in the project's own namespace, [built-in
workflows](builtin-workflows.md)).

It lasts `temporal.jwt_lifetime`, 10 minutes by default. The runner replaces it on the live client once two thirds of
its life has passed, which needs no reconnect, and retries a failed refresh every 5 seconds.

Temporal verifies it with the public key at `GET /api/v1/temporal/jwks`. That route is public because Temporal reads it
without a credential, and it holds nothing secret. One key is published at a time, and its id is a digest of it.

### The Temporal authorizer

The hosted Temporal server runs with fact's own authorizer (`deploy/temporal/server/authorizer.go`). Why: [Temporal
server with its own authorizer](../adr/2026-11-30-temporal-server-with-own-authorizer.md).

A `worker` role may poll, heartbeat and complete activity tasks on `runner-*` and `past-cap-*` queues, in the namespaces
its JWT names and no other.

With `TEMPORAL_RUNNER_WORKFLOWS=true` it may also run workflow tasks, poll the `control` queue, make worker versions
current and ask whether a run is closed (`DescribeWorkflowExecution`, which frees [a closed run's slot](runners.md)), in
a project's namespace (`fact-*`) only. The setting is off by default and on in the hosted factory. Every command a
workflow task carries stays inside that namespace.

It never starts, signals or terminates a workflow directly. Temporal's default authorizer has no role between reading
and writing, and polling counts as a write there.

It may not count workflows in any namespace: a runner asks the API which of its versions still need a worker (What a
pool token reaches, above).

## A GitHub runners job

A GitHub runners job has no pool token, and nothing of fact's is in its repository's Actions secrets or its inputs. It
exchanges the OIDC token GitHub gives it at `POST /api/v1/runner/github-job/credentials`.

That token is verified against GitHub's key set, with the issuer and the audience `github_runners.audience` (401
otherwise). It passes this one route and no other.

The exchange answers only when all of this holds, 403 otherwise:

- the token's Actions run is recorded as fact's dispatch for a run, and that run has not finished;
- the token's repository is the recorded one, a repository of the run's project, and confirmed;
- the job runs `.github/workflows/fact-runner.yaml`, or the workflow a `github` pool of the project names, on the
  repository's default branch.

So a workflow file pushed to a branch, or another workflow of the repository, gets nothing.

It returns the run's project, a Temporal JWT for that project's namespace alone, and a run token. A run token keeps the
job to the one run it was dispatched for.

It returns no harness credential: the job fills its harnesses' secrets from the project's Actions secrets. Why: [Secrets
come from the runner](../adr/2026-12-03-secrets-come-from-the-runner-fact-stores-none.md).

The job watches `GET /api/v1/runner/runs/{run_id}/status` and exits once its run has ended.

### Dispatching the job

A runner has no App key, so the API dispatches, finds and cancels a run's job for it: `POST
/api/v1/runner/runs/{run_id}/github-job/dispatch`, `/find` and `/cancel`, with the run's token.

The API takes only the runner workflows of the project's `github` pools (422 otherwise), in its confirmed repositories
(403 otherwise). It cancels only the Actions run recorded for that run (409 otherwise).

It dispatches only while the run is active. Finding and cancelling also work within 30 minutes of the run's end.

The API writes the dispatch record itself when it finds the job, because the exchange trusts that record: a run's own
credential must never write it.

How the job runs is in [GitHub runners](github-runners.md).
