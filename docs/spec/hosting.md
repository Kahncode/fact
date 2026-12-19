# Hosting

Where each part of the hosted factory runs, what its Temporal server must do, its environments, and how one project can be worked on by several factories. Setting it up is in the [deploy guide](../guides/deploy.md); how it moves to a new version is in [upgrades](upgrades.md).

fact's control plane runs in the cloud while runners stay wherever the compute is. A local `fact dev` needs no cloud at all and runs the same split.

Why: [Railway and Supabase, with a Temporal server of our own](../adr/2026-11-27-cloud-on-railway-and-supabase-with-self-hosted-temporal.md).

## What runs where

```mermaid
flowchart LR
    subgraph CF["Cloudflare (sofact.dev DNS)"]
        APP["app.sofact.dev (browsers)"]
        APIH["api.sofact.dev (webhook, runners, CI)"]
        TA["temporal-admin.sofact.dev (Cloudflare Access)"]
    end
    subgraph RW["Railway project, one environment"]
        API["api: FastAPI + UI, start_next, webhooks"]
        SY["sync (always on)"]
        CW["control-worker (replicas)"]
        T["temporal (TLS, JWT authorizer)"]
        TDB[("temporal-db")]
        TUI["temporal-ui"]
    end
    subgraph SB["Supabase"]
        DB[("factory database")]
        AU["Auth"]
        ST[("Storage")]
    end
    PC["A project's runner"]
    GH["GitHub"]
    APP --> API
    APIH --> API
    TA -->|"Cloudflare Tunnel"| TUI --> T
    API --> DB
    SY --> DB
    SY --> GH
    API --> T
    CW --> T
    T --> TDB
    CW --> API
    PC -->|"long-poll, JWT"| T
    PC -->|"pool token"| API
    PC -->|"presigned uploads"| ST
    GH -->|webhooks| API
    API --> GH
    CW --> GH
    API --> AU
```

| Piece | Where | What it does |
| --- | --- | --- |
| `api` | Railway, `app.sofact.dev` for browsers, `api.sofact.dev` for the webhook, runners and CI, both proxied by Cloudflare | Serves the UI and the API, runs `start_next`, takes GitHub's webhooks. Migrations are its pre-deploy command |
| `sync` | Railway, private, always on, one instance | The [task sync](task-mirror.md#the-sync-job): a full pass every hour, and the first sync of a new project with an external tracker |
| `control-worker` | Railway, private | The factory project's workflows and `fire_schedule`, with their control activities, never a project's code |
| `temporal` | Railway, `temporal.sofact.dev` | The Temporal server: the factory's namespace and one per project |
| `temporal-db` | Railway Postgres, private, with backups | Temporal's own database. Nothing else uses it |
| `temporal-ui` | Railway, private, `temporal-admin.sofact.dev` through a Cloudflare Tunnel and Cloudflare Access | For admins only, by an email allowlist |
| Factory database, Auth, Storage | Supabase | fact's own data, sign-in, and the artifact store |
| Email | Resend | [Invitations](access.md#sign-in-is-github-by-invitation), the site's [signup](site.md#signup) and any email Supabase Auth sends. Every email comes from `sofact.dev`, in one look. Notification email waits for user accounts |
| Runner | A machine the project brings | Its project's workflows, control activities, workspaces, agents and checks |

Several `api` replicas are safe: `start_next` holds a database lock per pool.

The control worker is stateless and scales by replicas. It is the only worker that holds the GitHub App key.

Supabase is reached through its pooler in session mode, because Railway has no outbound IPv6 and Supabase's direct connection is IPv6 only.

`temporal.sofact.dev` points at Railway's TCP proxy with no Cloudflare proxy in front, which does not pass raw TCP.

The Dockerfiles and the Railway project are code in the repository. Every service, its build, its networking and its variables are declared there. Secrets are declared but held by Railway.

Factory secrets (the App key, the database URLs, the signing keys, Temporal's certificates) are Railway service variables. The runner's are in its own `.env`.

A project is registered in one factory at a time until factories can share one, below.

### Supabase's emails

A deploy sets the subject and HTML of Supabase Auth's six sign-in emails, through Supabase's Management API: *Invite user*, *Magic link*, *Confirm sign up*, *Reset password*, *Change email address* and *Reauthentication*. Nobody pastes a template into the dashboard.

Why: a template pasted by hand is forgotten when the layout changes, and nothing shows that it is old.

They are generated from the layout of fact's own emails and committed, so a PR shows each change and a deploy of an older commit sends that commit's.

Only *Magic link* signs anyone in. *Invite user* opens the login page. The other four are emails fact never asks for, but Supabase's public sign-in API may send: they share one message, that fact signs in with GitHub and has no password, so nothing changed and the email can be ignored. Their button opens the login page, and they carry no link or code of Supabase's.

It is the last step of every deploy, the one by hand included, once the API runs the commit. It reads what Supabase has and sends only what differs, so an edit of these six on the dashboard lasts until the next deploy.

When Supabase refuses, the deploy fails with the new version live, and running it again finishes it, even though the API already runs that commit.

The deploy sets nothing else there. SMTP, the Site URL, sign-ups off and the security notices' switches are set once, by a person: they rarely change, and SMTP would put Resend's password in GitHub too.

The access token is a secret of the environment's GitHub environment, scoped to that one Supabase project and to the two permissions the call needs. It belongs to a person and expires, so someone renews it. It can change any sign-in setting, sign-ups included, as Supabase offers nothing narrower; only `main` can use it.

## Temporal on Railway

Temporal's database is operational state, not the record. It holds every open workflow: histories, timers, signals and gates. A closed workflow is kept 14 days, then deleted.

Temporal has a Postgres of its own because it need not share fact's storage, and so it stays off Supabase's connection budget.

fact's own database holds what is kept about runs. Nothing reads Temporal for history or reporting.

A waiting workflow holds no worker. Its state is in that database, and any worker on its queue resumes it by replaying its history.

The server's schemas are brought up to date at every start, and the factory's namespace is registered when missing. fact's image does this itself, since Temporal no longer publishes its `auto-setup` image past 1.29. An upgrade goes one minor version at a time.

### Two frontends

The public frontend serves TLS and checks a JWT whose `permissions` claim is `<namespace>:<role>`, against the keys fact's API publishes.

The internal frontend has neither TLS nor an authorizer. It serves the API, the control worker, the Temporal UI and the server itself on Railway's private network, and is never proxied. The private network is the trust boundary.

### The authorizer is fact's own

Temporal's default authorizer ranks roles as numbers and counts polling and completing as writes, like starting or terminating. A server with configuration only would let a runner do everything or nothing.

fact builds the stock server with one change, its authorizer. Why: [A Temporal server with our own authorizer](../adr/2026-11-30-temporal-server-with-own-authorizer.md).

A `worker` token reaches only the namespaces it names: its role is looked up for the call's own namespace.

In any of those namespaces, a `worker` token may describe the namespace, poll activity tasks on `runner-*` and `past-cap-*` queues, heartbeat and complete them by task token (never by workflow and activity id), and report its worker's heartbeats and shutdown.

In a project's namespace, `fact-*`, it may also poll and complete workflow tasks and the control queue, answer queries, read a history, and make its worker deployment's version current. Every command there stays inside the project's own namespace.

Every other call and every other role goes to Temporal's default authorizer. `write` and `admin` keep their default meaning.

### The certificate is from a private authority

Runners trust only fact's certificate authority, whose key is kept offline. Its certificate for `temporal.sofact.dev` is valid two years, and the server warns 30 days before it expires.

Let's Encrypt by DNS would put a Cloudflare token able to edit the domain's DNS in a Railway service, and add a renewal every 60 days. Runners are fact's own code, so pinning costs nothing, and only fact's authority can then vouch for the endpoint.

### Limits

A worker token of a namespace may poll any `runner-*` or `past-cap-*` queue in it, another pool of the same project included, until the token names its pool.

Every runner's token names the factory's namespace too, where AI edit runs on projects' pools. It may poll another project's AI edit queue there, until those runs live in their subject's namespace.

A task token is not signed, so a worker token with a forged one could complete an activity it never polled.

A runner's own Temporal calls beyond these, such as describing a run whose slot it frees, are refused on the public frontend until they are on the authorizer's list.

## Three environments

From 1.0 there are three environments: development, staging and production.

Development is `fact dev` on a developer's machine, from source, with its own data.

Staging and production are Railway environments, each with its own Supabase project, Temporal and GitHub App.

Every green build of `main` deploys to staging within the hour: [upgrades](upgrades.md#deploys).

Staging runs a canary project end to end: a small repository of its own, with a scheduled task and a ready issue. It also takes the fact tasks routed to it.

Production deploys only a release that a person cuts from a version staging ran green, by tag, `v<version>`.

A rollback is releasing the previous version again. Migrations allow it because from 1.0 they expand, then contract: [upgrades](upgrades.md).

Once fact builds itself on production, a merge that deploys at once could break the factory that has to fix it. The release gate is there for that.

Until 1.0 production is the only hosted environment, and there are no git tags.

### `.railway/` changes through the environments

One `railway.py` describes both environments. It takes what differs (domains, sizes, the secrets each declares) from the environment.

A PR that changes `.railway/` is planned against staging with a token that reaches staging alone, and needs no approval. A `railway.py` written by a misled agent can then harm nothing else.

Merging the PR applies that pinned plan to staging.

Cutting a release plans against production. A person reviews that plan, and the release applies it as pinned.

A plan pins its environment's configuration version, so a plan made against staging can never apply to production.

Until 1.0 the plan runs a PR's `railway.py` with production's token, so it waits for a maintainer's approval, given once they have read the change.

Approving a run of untrusted code that holds a production credential guards the wrong thing. The approval belongs where production changes, on its plan.

A read-only token would also remove the wait: Railway's project tokens have no role, but the account token of a user who is only a Viewer of the project reads and changes nothing. Whether a plan works without the variables a Viewer cannot see is untested.

## Routing a project's work between factories

From 1.0 one project, fact's own first, can be registered in several factories: production, staging and a developer's local one. A label on each issue says which runs it.

`fact:factory-<name>` routes an issue to the factory of that name, its `factory.name` setting. An issue with no such label is production's.

Every factory but the named one treats a routed issue as not ready, so an issue never runs in two factories at once.

A maintainer applies the label. Trust is each factory's own: each has its own GitHub App, so one factory's bot never makes an issue trusted for another.

Moving the label between runs moves the task. The next run, in the other factory, resumes the branch and the PR from GitHub, without the handoff note, which stays in the first factory's artifact store.

A machine serves several factories with one runner per factory, each with that factory's pool token.

Routing is for:

- work that needs a fact not released yet, which staging already runs
- work that could break the factory running it: the runner, the sandbox, the lifecycle, fact's own workflows
- a difficult migration, tried on staging's data first
- work that depends on one machine, on a local factory

Routing does not keep a migration from production. Production still takes it with its release, protected by the release gate and by migrations that expand, then contract.

Runs made elsewhere are not in production's history, Insights or public view, and staging's are lost when it is reset. GitHub keeps their PRs.

The release gate leaves production behind `main`, and some of fact's work is safest built by a factory whose failure costs nothing.
