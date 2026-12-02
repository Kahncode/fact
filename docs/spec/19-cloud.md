# Cloud deployment, runners and auth (M5)

M5 runs fact's control plane in the cloud while runners stay wherever the compute is (in M5, your PC). Local `fact dev` keeps working with no cloud at all, and runs the same split.

## What runs where

```mermaid
flowchart LR
    subgraph CF["Cloudflare (sofact.dev DNS)"]
        APP["app.sofact.dev"]
        TA["temporal-admin.sofact.dev (Cloudflare Access)"]
    end
    subgraph RW["Railway project, production"]
        API["api: FastAPI + UI, start_next, webhooks"]
        SY["sync (Railway cron, hourly)"]
        CW["control-worker (replicas)"]
        T["temporal (TLS, JWT authorizer)"]
        TDB[("temporal-db: Railway Postgres")]
        TUI["temporal-ui"]
    end
    subgraph SB["Supabase"]
        DB[("factory DB")]
        AU["Auth"]
        ST[("Storage")]
    end
    PC["Runner worker on your PC"]
    GH["GitHub"]
    APP --> API
    TA --> TUI --> T
    API --> DB
    SY --> DB
    SY --> GH
    API --> T
    CW --> T
    T --> TDB
    CW --> API
    PC -->|"long-poll runner-<pool> (JWT)"| T
    PC -->|"runner token"| API
    PC -->|"presigned uploads"| ST
    GH -->|webhooks| API
    API --> GH
    CW --> GH
    API --> AU
```

| Piece | Where | Notes |
| --- | --- | --- |
| `api` | Railway service, `app.sofact.dev` (proxied by Cloudflare) | FastAPI serving the built UI; `start_next` and the GitHub webhook endpoint; migrations as its pre-deploy command. Several replicas are safe: `start_next` holds a per-pool Postgres advisory lock |
| `sync` | Railway cron service, private, every hour | The task sync job (`python -m fact.api.sync`, same image as `api`), stops after 55 minutes so runs never overlap (`12-integrations.md`) |
| `control-worker` | Railway service, private | Workflow code and control activities only (below); stateless, scaled by replicas. Clones the projects' home repositories it loads workflows from into its ephemeral disk at start |
| `temporal` | Railway service, `temporal.sofact.dev` (DNS-only to Railway's TCP proxy: Cloudflare's proxy does not pass raw TCP) | Self-hosted Temporal server, public frontend over TLS with Temporal's JWT claim mapper and fact's authorizer (below), an internal frontend for the private network; one namespace in M5 |
| `temporal-db` | Railway Postgres, private, backups on | Temporal's own database, nothing else uses it |
| `temporal-ui` | Railway service, `temporal-admin.sofact.dev` behind Cloudflare Access | Admins only (GitHub or one-time email code, an email allowlist) |
| Factory DB, Auth, Storage | Supabase (Pro) | Reached through Supabase's pooler in session mode (Railway has no outbound IPv6, Supabase's direct connection is IPv6 only) |
| Email | Resend | Supabase Auth's emails in M5; notification email waits for user accounts |
| Runner worker | Your PC (`fact runner`) | Workspaces, agents, checks; your Claude Code login |

Dockerfiles and the Railway project (`.railway/railway.py`, Railway's Infrastructure as Code: every service, its build, networking and variables, secrets declared but held by Railway) live in the repository. The first deploy is applied by hand; after it CI deploys every version bump (below).

**Upgrades (decided 29 Nov 2026).** The cloud upgrades itself, with nobody at the runner's machine, and never stops all execution:

1. **A version bump deploys** (until 1.0, decided 1 Dec 2026; production will need another trigger, not designed yet). CI is the only deploy trigger: Railway's own auto-deploy is off on every service, so a push that keeps the version (planning's spec pushes) deploys nothing (#117: no service in `.railway/railway.py` names a branch; CI's deploy applies it with `api` and `sync` at the pushed commit). A push to `main` that changes the version in the root `pyproject.toml` (a patch included) deploys once CI is green: CI deploys the API service (the task sync with it), which runs its migrations first; the control worker follows (6). A commit that keeps the version deploys nothing; a red CI deploys nothing. A `.fact/` change needs no deploy (config versions, `06-workflow-authoring.md`).
2. **Workers follow the API.** The control worker and every runner read the API's version (`GET /api/v1/version`) every minute. When it moves, each starts the new version next to the one it runs, as `fact dev --follow` adds a generation, so no worker runs ahead of the database. The runner on your PC upgrades itself the same way: it only has to be on.
3. **Only workers run two versions.** The API, the UI, the database, Temporal and the task sync always run the newest version, and the API stays backward-compatible for the old workers (the OpenAPI snapshot). The old version lives on only in the control worker (its workflow code and control activities) and on the runners (its workspace activities), and new runs start on the new version.
4. **Active runs finish on their version; waiting runs restart.** A run is pinned to the version that started it and never moves to another: Temporal replays a run against its own workflow code, and no version number says whether newer code replays it the same way. A run holding a slot (computing, or waiting for CI) finishes on the old version. A run in a long wait (a person, a review, a usage reset; it holds no slot and no workspace, `10-observability.md`) is stopped at once (reason `upgrade`) with its handoff note, keeping its branch and PR, and its task starts again on the new version as a manual start, which re-requests the review or asks its question again if it needs to. Every version bump does this, a patch included.
5. **An old version goes once drained, within a limit.** When its last active run ends, its workers stop and it is deleted. Draining is bounded by time, not by a count of versions: however many versions land meanwhile (frequent before 1.0, in big refactors), each active run keeps its full drain limit, and the versions alive are only those released within it:
   - **Drain limit** (`upgrade.drain_limit`, a factory setting, default 2 h, counted from when the version stopped being current): a run still open on the old version then is stopped gracefully (reason `upgrade`), writing its handoff note, and its task starts again on the current version, as in 4.
   - **Stop limit** (`upgrade.stop_limit`, default 10 min): a run that has not shown `stopped` by then is terminated, as Terminate at once does. The API records it `stopped` and its task starts again from its pushed branch and PR, with no handoff note (every step that writes has already pushed its commits); a workspace it left is removed by the cleanup.
   There is no age limit that keeps waiting runs on old versions, and no cap on the number of draining versions; revisit both at 1.0, when a cap of two may fit the cloud.
6. **The control worker is not redeployed on a version bump.** Its image is a supervisor that follows the API like a runner (2). At start (a crash, a redeploy of its own image) its disk is empty: it fetches and serves the current version and every older version that still has open runs, as `fact dev` starts every generation with runs after a reboot, and those drain as in 4 and 5, their drain limit still counted from when each stopped being current (recorded with the version, not in the process). Stopping a run gracefully, which writes its handoff note, needs that run's own workflow code, so a version is never dropped while it has open runs.
7. **A breaking migration** (before 1.0) stops every open run, migrates and restarts their tasks with their handoff notes (`14-dogfooding-and-safety.md`, A breaking upgrade), automatically in the cloud too. From 1.0, migrations go expand and contract instead, and nothing stops every run.

These rules are the hosted factory's. Local `fact dev --follow`, per commit or per version, stays as built (`14-dogfooding-and-safety.md`): there, runs finish on their own generation however long they wait.

**Temporal's database is operational state, not the record.** It holds every open workflow (histories, timers, signals, gates), so losing it loses every run in flight: it is backed up. A closed workflow is kept for the namespace retention (14 days) and then deleted. fact's own database holds what is kept about runs (runs, steps, costs, outputs); nothing reads Temporal for history or reporting. A waiting workflow holds no worker: its state is in that database, and any worker on its queue resumes it by replaying its history.

## Control and runners

**The control worker does no compute.** It runs workflow tasks and light I/O: the GitHub API (PRs, labels, comments, merges), the factory API and database, notifications. Everything that touches a workspace runs on a runner: preparing and tearing down workspaces, git (commit, push, the diff for classify signals), checks, agent sessions (classify included), transcripts. Activities are routed by the queue in their spec: control activities on the control queue, runner activities on `runner-<pool>`.

**Pools and runners (decided 29 Nov 2026).** A runner pool is configuration, not a process: a named entry (kind, `max_concurrent_runs`, sandbox limits) in the factory settings, and in the organization config from M8 (`05-domain-model.md`). Pools belong to the factory (later the organization), not to a project: a project names the pool it runs on (`runner_pool: <name>` in `.fact/project.yaml`), and later workflows choose among several. A pool's name is unique in its organization, and each organization has its own Temporal namespace, so `runner-<pool>` is unique wherever it is polled. A runner is one process serving a pool: it runs up to its slots' worth of runs at once, each in its own sandbox (the `docker` pool's container per run), so one machine runs one runner. On a machine you enroll, `fact runner` starts a persistent runner in the foreground (its slots: the pool's cap, or `--slots`); `fact dev` starts one itself, so in development you never type it. Pools that can spawn runners (GitHub runners, Daytona) start an ephemeral one per run. Running `fact runner` as an OS service is backlog work.

**Workflow code of several tenants (open, 30 Nov 2026).** Project workflows run in the factory's workers (`14-dogfooding-and-safety.md`, Repository code runs in a sandbox), which is sound while one organization owns every project. A factory serving several organizations cannot load one tenant's workflow code next to another's: each tenant's workflow workers would need an isolated process of their own, and the loader's check would move to a sandbox. Not designed yet.

**A run sticks to one runner machine.** A `local-worktree` workspace is on one disk, so once `prepare_workspace` lands on a machine, every later runner activity of the run goes to that machine's own queue (`runner-<pool>-<machine id>`) until teardown. A machine that disappears times its activities out and the run ends `needs_human` until workspace recovery exists (`tasks/backlog.md`, Distributed runs).

**How a runner connects.** A runner opens outbound connections only, like a GitHub self-hosted runner, so it works behind NAT on any infrastructure:

- It authenticates to the API with its pool's **pool token** (created through the API, `POST /api/v1/pools/{pool}/tokens`, until a page is designed, later the organization's; long-lived, shared by the pool's runners, which tell themselves apart by machine id) and exchanges it for a short-lived **Temporal JWT** that fact's API issues (fact publishes its JWKS; Temporal's built-in JWT claim mapper verifies it, fact's authorizer decides what it allows). The JWT carries `<namespace>:worker`: poll and complete activity tasks on `runner-*` queues, never start, signal or terminate workflows (fact's authorizer, below). The runner refreshes it before it expires.
- It long-polls its pool's queues on `temporal.sofact.dev` over TLS. Temporal keeps retries, heartbeats, timeouts and cancellation.
- Later, with organizations (M8), each organization gets its own namespace, so a customer's runner can only ever see its organization's work.
- A Daytona pool needs none of this: it is a worker the factory hosts (its own service, not the control worker) that drives sandboxes through Daytona's API. Self-hosted connectivity is for machines the factory cannot host.

**Temporal on Railway (spike #105, 30 Nov 2026).** What the `temporal` service runs, checked by `scripts/temporal_jwt_check.py` (a worker JWT completes an activity and is refused starting, signalling and terminating a workflow; no JWT and a JWT from an unknown key are refused):

- **Image:** Temporal server **1.32.2** (`docker/temporal.Dockerfile`), with `temporal-sql-tool` and the `temporal` CLI from `temporalio/admin-tools:1.32.2`. Temporal no longer publishes `auto-setup` past 1.29, so `deploy/temporal/start.py` does its work: it brings the `temporal` and `temporal_visibility` databases' schemas up to date at every start, starts the server and registers the namespace (14-day retention) when missing. A deployment on the former 1.27 image moves to it on an emptied `temporal-db` after draining its runs, not by upgrading the database across four minor versions (`docs/deploy.md`, Upgrading a deployment made before fact's Temporal build); later upgrades go one minor version at a time.
- **Config** (`deploy/temporal/config.yaml`, a template the server fills from the service's variables): the public frontend (7233, behind the TCP proxy) serves TLS and runs the default JWT claim mapper (the `permissions` claim, `<namespace>:<role>`) with keys from a JWKS URL (`TEMPORAL_JWKS_URL`: the API's `GET /api/v1/temporal/jwks` over the private network, #111; without it, a file `start.py` writes from the `TEMPORAL_JWKS` variable, which the check uses). An **internal frontend** (7236, no TLS, no authorizer) serves the callers on Railway's private network: the server's own worker service, `start.py`, the `api`, `control-worker` and `temporal-ui` services (`fact.production.yaml`). It is never proxied: the private network is the trust boundary, as before.
- **A custom build was needed, for the authorizer.** Temporal's default authorizer gives the `worker` role nothing: it compares roles as numbers (`worker` is the lowest) and counts polling and completing as writes, like starting, signalling or terminating, so a config-only server lets a runner either do everything (`write`) or nothing. `deploy/temporal/server/` builds the stock server with one change, fact's authorizer: a `worker` JWT may describe its namespace, poll activity tasks on queues named `runner-*` only, heartbeat and complete them by task token (never by workflow and activity id), and report worker heartbeats and shutdown; every other call and every other role goes to Temporal's default authorizer. Workflow tasks stay with the control worker (their commands can start or signal workflows). `<namespace>:write` (the control worker's, once it leaves the private network) and `admin` keep their default meaning.
- **Certificate: a private CA the client pins**, not Let's Encrypt. The CA (its key kept offline, in the password manager) signs a certificate for `temporal.sofact.dev` valid two years; the frontend reads it from Railway variables, and runners trust only that CA (the runner's `--ca-cert`, later shipped with fact). Why: Let's Encrypt by DNS-01 would put a Cloudflare token able to edit `sofact.dev`'s DNS in a Railway service and add a renewal process (and a reload) every 60 days to a spike's image; runners are fact's own code, so pinning costs nothing, and only fact's CA can then vouch for the endpoint. The server logs a warning 30 days before the certificate expires; renewing it is a redeploy with new variables (`docs/deploy.md`).
- **Limits left open:** any worker JWT of a namespace may poll any `runner-*` queue (another pool's included) until the JWT names its pool; a task token is not signed, so a worker JWT holding a forged one could complete an activity it never polled; the runner's own Temporal calls beyond polling (drainage reads, Upgrades above; describing a run whose slot it frees) are not on the authorizer's list yet, so through the public frontend they are refused.

**Credentials stay where they belong.**

- The GitHub App private key lives only in the cloud. A runner asks the API for an installation token narrowed to the run's repositories, `contents: read` for its commands and `contents: write` and `workflows: write` for the push, granted only for an active run assigned to its pool. Tokens never travel in a Temporal payload.
- Artifacts (logs, transcripts) go straight from the runner to storage through presigned upload URLs the API issues for the runner's own runs: no storage credentials on the runner, no bytes through the API. Locally the same calls hit the local artifact store.
- Harness credentials are harness accounts, organization resources (`05-domain-model.md`): steps choose harness, model and arguments in project config and name an account. The account store (credentials kept encrypted in the factory database and handed to a runner for its own active runs, like the GitHub token) comes with organizations (`tasks/backlog.md`); in M5 the one account is the Claude token (`setup-token`) in the runner's `.env`.
- Cloud secrets (App key, database URLs, session and token signing keys, Temporal certificates) are Railway service variables until the secret-store design; the runner's are in its `.env`.

**Usage limits belong to the harness account.** The factory database is the single source of truth for each account's usage windows (decided 1 Dec 2026), keyed by the account itself (for Claude, the OAuth account the token belongs to, so runners on one subscription share its rows and runners on two do not mix). Only runners hold the credentials, so a runner reads the harness's usage endpoint, but never on its own schedule: it first claims the account's read from the API, which grants it to one caller per interval (5 minutes) for the whole factory, every machine and worker generation included, and refuses it before the account's stored `next_read_at`. The winner reads and writes the windows; a refusal of the read (a 429, honouring `Retry-After`, else backing off exponentially) is stored as `next_read_at`; everyone else uses the stored windows. Windows an agent step's stream reports are written the same way. Every runner of an account decides its pause from those stored windows, so they all pause and resume together. While an account's window is inside the reserve, the runner takes no new run needing that account (in M5, with one account, it advertises no slots) until the reset and reports "paused until" so the UI can say why. The factory has no usage gate of its own: it only sees a pool's live capacity, and with none, work for that pool waits. A session that hits the limit mid-run keeps the `rate_limited` pause and resume (`10-observability.md`).

**Local dev runs the same split.** `fact dev` starts a control worker and a runner worker as two processes, with SQLite, the local artifact folder and the Temporal dev server, and the local auth provider below. Nothing in the split is exercised only in the cloud.

## Auth

The deployment is on the public internet and runs code on your machine, so every route is authenticated, deny by default. Each route declares exactly one class:

| Class | Who | Credential |
| --- | --- | --- |
| `user` | A person signed in to the UI or CLI | Supabase Auth JWT, verified against Supabase's JWKS |
| `runner` | A runner worker | Pool token: only runner routes, only its own pool's runs. A GitHub runners job has no runner token: it exchanges its GitHub OIDC token for credentials limited to the one run it was dispatched for (`09-runners-and-harnesses.md`) |
| `service` | Internal callers (the control worker, other factory services) | Service token |
| `webhook` | GitHub | The App's webhook HMAC signature |
| `presigned` | A runner, on the local artifact store only | The URL's own expiry and HMAC signature, valid for one method and key; issued by `POST /artifact-urls` (a `runner` route) in place of Supabase Storage's presigned URLs |
| `public` | Anyone | `/health`, `GET /api/v1/version` and the Temporal JWKS (`GET /api/v1/temporal/jwks`, which Temporal reads) only (read-only, no side effects) |

- **Accounts** (M5; `16-decisions.md`, Sign-in is GitHub, for M8): sign-ups are off in Supabase Auth and accounts are created on the dashboard, so the accounts that exist are the allowlist, and every account is an admin, so every account sees factory problems (`11-ui-and-notifications.md`, Refusals). From M8 accounts are still made only on the dashboard and sign-ups stay off, with no sign-up UI; people sign in with GitHub, `POST /api/v1/auth/session` refuses a cookie to an account with no role on any project (and no factory admin flag), and factory admins may also sign in by email link; factory problems go to factory admins. Setting this up: `docs/deploy.md`.
- **Access is a table read from our database** (M8, `16-decisions.md`, Access comes from GitHub, one way): `users` (Supabase user id, GitHub id and login, `factory_admin`) and `project_access (user, project, role, source, checked_at)`, filled from the GitHub App's read of the viewer's permission on a project's home repository at sign-in, by the `member`, `membership` and `team` webhooks and by a background refresh of rows past their time to live. A removal deletes the row at once; a `member` or `admin` row past its maximum age with no successful refresh stops counting (fail closed), a `viewer` row does not. Requests never call GitHub for a decision.
- **Tokens** (pool and service) are random, stored hashed, scoped and revocable, sent as Bearer tokens. Pool tokens are created and revoked through the API (`POST /api/v1/pools/{pool}/tokens`, `DELETE .../tokens/{id}`, a `user` route: a session or the service token) until a page is designed; the service token the control worker uses is a Railway variable. The CLI has no token of its own: its commands operate the local machine (`16-decisions.md`, The UI is the product).
- **The browser uses a session cookie** (httpOnly, `Secure`, `SameSite=Strict`, with an `Origin` check on writes), so `EventSource` streams authenticate like every other call. Hosted, the UI exchanges its Supabase JWT for it; locally, `fact dev` opens a one-time sign-in URL that sets it.
- **The change stream is per subscription.** A client of `/stream` names the topics its page shows (a project, a run) and receives only their hints, never every project's; from M8 the API also refuses topics of a project the caller has no role on (a factory admin's stream carries the projects they have a role on, as their Home does).
- **Every route also declares a policy** (1 Dec 2026): a reusable FastAPI dependency that carries its data (`fact.api.auth.policy`): `public()`, `webhook()`, `runner()`, `service()`, `factory_admin()` (the global operator routes: scheduler, usage, versions, pools, upgrades, pool tokens; a factory admin; any signed-in account until M8), and `project(read|write, resolver)`; M8 adds `can` and `listed` over the access table, with `admin` and `member` meaning a role on the project. A resolver finds the project from the path's project name, a run id, a task key, a gate or an artifact key (its `runs/<run>/` prefix), and when a path holds a project and a nested resource, the resource must belong to it. Every decision is one `can(viewer, project, action)`, and what a person's Home, Inbox, notifications and stream list is `listed(viewer, project)`: a factory admin passes `can` on every project, by link, and `listed` only on those they have a role on. Until M8 a signed-in account may do anything to any project but the internal ones. Every write records its `actor`, the user id, and an action by a factory admin on a project they have no role on also records `via: factory_admin` (the audit log).
- **Public projects** (1 Dec 2026, `16-decisions.md`): an anonymous visitor passes only a `project(read)` route on a public project, only on a GET with no side effect. A private, internal (a project of the `factory` organization) or unknown project answers 404 whatever the route. Nothing global is anonymous: no project list, home or search (direct links only), and the Inbox, Settings, onboarding and usage are not. `/stream` for an anonymous visitor requires one project, a public one, receives only its hints, closes at its next event once the project is private again, and counts toward a cap on anonymous connections (a plain count). Responses for a public project carry `Cache-Control: no-store`, so making it private takes effect at once; Cloudflare rate limits by IP in front of the API.
- **Views, not files:** an anonymous visitor reads a step's `log` and `transcript` through typed routes (by run, stage, attempt and `OutputName`, the project found through the run), never through `GET /artifacts/{key}`, which stays for signed-in users, with its project found from the key's `runs/<run>/` prefix (a key is not a secret: the run id is in every URL and PR footer, so the project check is the protection, not the key). No anonymous download, session file, handoff note or raw diff.
- **The scrubber:** every anonymous response of a log or transcript passes `fact.core.scrub`, line by line: the exact values of the API's own secrets (its settings' tokens and keys, every token it minted) and a short curated list of vendor-prefixed patterns (GitHub tokens, `sk-ant-`, `AKIA`, Slack, private key blocks, bearer headers); no entropy detection, no dependency. It is applied on read, so storage keeps the truth, and it is a safety net: the runner's own OAuth token is caught by its pattern only.
- **Tests guard it:** a test enumerates every route of the app and fails on a route with no class or no policy, and compares the route-to-policy map with a committed snapshot, so a new or loosened route is a reviewed diff. A generated matrix sends each route every principal (anonymous, user, runner, service, webhook) against a public, a private and an internal project, with its expected status in the test's own table, not production's `can()`; fixtures fill each path parameter, and a parameter kind with no fixture fails the test. Another request goes to every nested resource through the wrong project, expecting 404, and a walk over the anonymous-reachable routes with the three projects seeded asserts that nothing of the private or internal one appears. Anonymous never passes a non-GET route. Every route also answers only 401/403 with missing, wrong or wrong-class credentials.
- **Local dev** runs the same checks against a local provider: `fact dev` generates a token in `data_dir` and gives it to the workers and the UI's sign-in URL. Auth is never switched off, and local dev needs no Supabase.
- **Admins reach Temporal** through the Temporal UI behind Cloudflare Access, or the `temporal` CLI with an admin JWT. Neither is public.

## Webhooks

Once hosted, the GitHub App's webhook is on, pointed at the API. Webhooks wake things up; GitHub stays the state:

- A delivery is verified (HMAC) and stored by its `X-GitHub-Delivery` id, so a duplicate does nothing. A delivery whose handling failed is forgotten, so its redelivery is handled; the sync job prunes ids older than 30 days.
- Issue events (opened, labeled, closed, deleted, transferred, sub-issues, dependencies) hydrate the task mirror and call `start_next`. PR reviews, comments and check-suite completions signal the waiting run to read GitHub now: the waits (`wait_for_ci`, `wait_for_review`, `wait_for_answer`) are control activities on the hosted control worker, so a runner on your PC is never involved until there is work to resume. Each wait races its poll against the signal and polls at once when woken, rather than sitting out its retry backoff.
- A run's polling stays as a slow fallback, so a lost delivery only delays: `wait_for_ci` every 60 seconds, reviews and answers every 10 minutes, all with `ETag`s. GitHub does not redeliver a failed delivery by itself; for tasks, the hourly sync job recovers it.
- Local dev keeps today's short polling (a smee.io channel can forward deliveries if wanted).
