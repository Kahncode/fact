# Deploy fact

How to set up the hosted factory, in order: the control plane on Railway, the factory database and sign-in on Supabase, email through Resend, DNS and admin access through Cloudflare, and a runner on your machine. What each part must do is in [Hosting](../spec/hosting.md). Why these providers: [Cloud on Railway and Supabase](../adr/2026-11-27-cloud-on-railway-and-supabase-with-self-hosted-temporal.md).

Never deploy without the owner's explicit yes.

## What gets deployed

| Railway service | Built from | Public at |
| --- | --- | --- |
| `api` | `docker/api.Dockerfile` (the API and the built UI) | `app.sofact.dev` for browsers, `api.sofact.dev` for the webhook, runners and CI, both proxied by Cloudflare |
| `control-worker` | `docker/control-worker.Dockerfile` | Private |
| `sync` | `docker/api.Dockerfile`, the task sync service: always on, one instance | Private |
| `temporal` | `docker/temporal.Dockerfile` (Temporal's server) | A TCP proxy at `temporal.sofact.dev` (DNS only), only while a runner connects |
| `temporal-db` | Railway's Postgres | Private |
| `temporal-ui` | `docker/temporal-ui.Dockerfile` (Temporal's web UI) | Private: only through the Cloudflare Tunnel, at `temporal-admin.sofact.dev` behind Cloudflare Access |
| `cloudflared` | `docker/cloudflared.Dockerfile` (the Tunnel) | Private: it dials out to Cloudflare |

The demo (`demo.sofact.dev`) is one service in a Railway environment of its own, deployed by hand: [Deploy the demo](deploy-demo.md).

`.railway/railway.py` declares every service: its build, commands, healthcheck, restart policy, volume, domain, private host, TCP proxy and variables. Only secret values live in Railway.

`temporal-ui` and `cloudflared` have no Railway domain and no TCP proxy. Railway's edge routes by Host and SNI, so a request sent straight to a Railway domain would reach Temporal's UI around Cloudflare Access, and that UI can terminate or reset runs. The Tunnel is the only way in.

Every image runs with `FACT_ENV=production`, which reads `fact.production.yaml` over `fact.yaml`: data in `/data`, Temporal and the API on Railway's private network, webhooks on, and the factory's own pool `_factory/docker`. A `FACT_*` environment variable overrides both files (`__` for nesting). Secrets are never in a file.

`api` runs `python -m fact.core.migrate` before each deploy. A migration that fails stops the deploy, and the running version keeps serving.

### Try the API image

CI's `images` job builds the `api` and `control-worker` images, and checks that `api` migrates and serves `/health` and the UI on SQLite. By hand, with Docker:

```
docker build -f docker/api.Dockerfile -t fact-api .
docker run --rm -p 8000:8000 fact-api
uv run --no-project python scripts/image_smoke.py fact-api
```

The second command serves `http://localhost:8000/health`, and the UI at `/`.

### Known limits

- **A sandbox image that does not build is not caught before its version is current.** Each runner builds its own images, so a version can become current although its Dockerfile fails on another runner of the project. That runner sends an `error` notification, and the version's runs there wait for a fixed version. Build `.fact/sandboxes/` in the project's CI before merging.
- **A runner cannot ask Temporal whether a run has closed.** fact's authorizer refuses that call through the public frontend. The runner serves runs, logs those refusals, and keeps a slot it cannot check. Which of its versions still need a worker it asks the API, which asks Temporal for it ([Upgrades](../as-built/upgrades.md), When a generation stops).

## Before you start

Accounts:

- Railway, on a plan with volumes and TCP proxies;
- Supabase Pro, for backups and the session pooler;
- Resend;
- Cloudflare, with the `sofact.dev` zone;
- admin of the fact GitHub App and of the GitHub repositories it serves.

On your machine: the Railway CLI, 5.77 or later (`npm i -g @railway/cli`; `railway config` is its Infrastructure as Code command), and this repository after `uv sync`.

Generate three secrets, each with `python -c "import secrets; print(secrets.token_urlsafe(48))"`, and keep them in your password manager:

| Secret | Variable | What it does |
| --- | --- | --- |
| Session secret | `FACT_SESSION_SECRET` | Signs the UI's session cookie; replacing it signs everyone out |
| Service token | `FACT_SERVICE_TOKEN` | What the control worker and the task sync send to the API. Anyone holding it can do what they do: never put it in the UI or a log |
| Webhook secret | `FACT_GITHUB_WEBHOOK_SECRET` | Signs the GitHub App's deliveries |

Generate the **Temporal JWT key**, `FACT_TEMPORAL_JWT_KEY`, the RSA key the API signs runners' Temporal JWTs with. Save this as a file outside the repository, run it with `uv run python <file>`, and keep what it prints in your password manager:

```python
from cryptography.hazmat.primitives import serialization as s
from cryptography.hazmat.primitives.asymmetric import rsa

key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
print(key.private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption()).decode())
```

Its public half is the JWKS Temporal trusts (`GET /api/v1/temporal/jwks`). To replace the key, change it and redeploy `api`: runners ask for a new JWT within minutes, and Temporal reads the JWKS again.

Have the GitHub App's App ID and a private key, a `.pem` from the App's settings, **Private keys**.

## The order

Follow it from top to bottom.

1. [The Supabase project](deploy-accounts.md#the-supabase-project): database, artifacts bucket, signing keys, sign-in.
2. [Email through Resend](deploy-accounts.md#email-through-resend).
3. [The Railway project](deploy-railway.md#the-railway-project), then its [service variables](deploy-railway-variables.md).
4. [The GitHub App](deploy-accounts.md#the-github-app).
5. [Cloudflare](deploy-accounts.md#cloudflare): DNS, the Tunnel and Access.
6. [Accounts and signing in](#accounts-and-signing-in).
7. [The first project](#the-first-project).
8. [The first pool tokens](#the-first-pool-tokens).
9. [Check the control plane](#check-the-control-plane).
10. [Connect a runner](connect-a-runner.md).

Then read [Operate the hosted factory](operate-hosted.md): the kill switch, backup and recovery.

## Accounts and signing in

1. Invite the person: **Invite beta-tester**, a page of Admin (`/admin/invite`), with the primary email address of their GitHub account. It creates their account on Supabase, confirmed, and sends them fact's invitation, whose button opens `https://app.sofact.dev/login`. Inviting an address again sends the email again. The page is listed once the factory can invite: `FACT_SUPABASE__SECRET_KEY` and `FACT_EMAIL__RESEND_API_KEY` set ([Email through Resend](deploy-accounts.md#email-through-resend)). The first factory admin, whom nobody can invite, is created in Supabase, **Authentication > Users > Add user > Create new user** with **Auto Confirm User**. Never use the dashboard's **Send invitation**: Supabase's link signs in by email, without a GitHub identity, which fact refuses for anyone but a factory admin; with fact's templates in place, its button opens the login page instead.
2. For a factory admin, who reaches every project, set the flag in **SQL Editor**. Only the dashboard can write it, never the person, and it counts from their next sign-in:

   ```sql
   update auth.users set raw_app_meta_data = raw_app_meta_data || '{"factory_admin": true}' where email = '<email>';
   ```

3. Anyone else signs in with GitHub and can add a project of their own: the GitHub App must be public for them to install it on their repository. To work on an existing project they need a GitHub role on its home: `write` or `maintain` makes them a `member`, `admin` an `admin`, and `read` a `viewer` when the home is private.
4. Open `https://app.sofact.dev/login` and sign in with GitHub, whose email must be the account's. The login page offers nothing else. A factory admin may also open `https://app.sofact.dev/admin/login`, where a signed-out browser asking for an admin page lands, and sign in with GitHub or a link by email: the link creates no account and comes back through `/login`, the one URL Supabase allows (`https://app.sofact.dev/login**`).

fact reads the person's role on every project from GitHub when they sign in. An account with no role sees only public projects until it adds its own. One with no GitHub identity and no admin flag is refused (403) and gets no session.

To remove someone, delete the user in Supabase. A session cookie already set stays valid until it expires (30 days), or until `FACT_SESSION_SECRET` is replaced, which signs everyone out.

## The first project

1. Choose **New project** in the UI and pick its home repository. fact checks that the App reaches it and that its `.fact/project.yaml` parses.
2. Its runs use every pool it declares under `pools` (a name, a priority and a cap), the highest priority first.
3. In the project's Settings tab, use **Sync labels** to create fact's labels on its task repository.

How a runner runs the pool (`docker` or `local`) is that runner's own choice. The project's workflows run on its runners too, so its tasks wait until one of its pools has a runner.

## The first pool tokens

A runner serves exactly the pools it holds a pool token of: the token is its only credential, and the service token serves no pool. Make one for each pool the runner will serve:

- `_factory/docker`, the factory's own pool, where the work fact does for itself runs, such as an AI edit of a project whose config does not read: a factory admin makes its token in Admin, Pools (`/admin/pools`);
- the pool each project runs on, such as `fact/docker`: an admin of the project makes its token in the project's Settings, Runners.

Without the UI, use the API with the service token. Set `FACT_SERVICE_TOKEN` in the shell for these commands only, never in a runner's `.env`, and name the token after the machine (`pc`):

```
curl -sS -X POST https://api.sofact.dev/api/v1/pools/_factory/docker/tokens -H "Authorization: Bearer $FACT_SERVICE_TOKEN" -H "Content-Type: application/json" -d '{"name": "pc"}'
curl -sS -X POST https://api.sofact.dev/api/v1/pools/fact/docker/tokens -H "Authorization: Bearer $FACT_SERVICE_TOKEN" -H "Content-Type: application/json" -d '{"name": "pc"}'
```

Each answer's `token` is shown only this once: keep it in your password manager.

`GET /api/v1/pools` lists every pool's tokens, and `GET /api/v1/pools/<project>` one project's. If a token leaks, revoke it with `DELETE /api/v1/pools/<project>/<pool>/tokens/<id>`.

## Check the control plane

- `https://api.sofact.dev/health` answers `{"status":"ok"}`, and the UI loads signed in.
- The `temporal` log ends with the `default` namespace registered.
- The `control-worker` log shows `worker_started` and no `workflow_load_failed`.
- A project's first start logs `temporal_namespace_registered` for its namespace, `fact-<project>`.
- The `sync` service's log shows a full pass ended, `task_sync_done`, within a few minutes of its start; the next one comes an hour after it started.
- `uv run --group deploy python scripts/railway_config.py plan` says the configuration is up to date, so nothing was changed on the dashboard.

Read a service's logs as JSON (`railway logs --service <service> --json`, or the dashboard's JSON export): the plain-text export keeps only the level and drops the message and fields.

If `control-worker` keeps starting the previous version after a deploy (a SHA `GET /api/v1/version` no longer names), use **Restart** on its latest deployment: it starts again from the API's current version. That is a bug of its supervisor, not of the configuration.
