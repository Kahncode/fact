# Deploying fact

How to set up the hosted factory (`docs/spec/19-cloud.md`): the control plane on Railway, the factory DB and sign-in on
Supabase, email through Resend, DNS and admin access through Cloudflare, and the runner on your PC. Follow the steps in
order. The first deploy is done by hand; CI deploying version bumps comes later (#117).

## What gets deployed

| Railway service | Built from | Config file | Public at |
| --- | --- | --- | --- |
| `api` | `docker/api.Dockerfile` (the API and the built UI) | `railway.toml` | `app.sofact.dev` (Cloudflare proxied) |
| `control-worker` | `docker/control-worker.Dockerfile` | `railway/control-worker.toml` | private |
| `sync` | `docker/api.Dockerfile` (cron, hourly) | `railway/sync.toml` | private |
| `temporal` | `docker/temporal.Dockerfile` (Temporal server) | `railway/temporal.toml` | TCP proxy, `temporal.sofact.dev` (DNS only) |
| `temporal-db` | Railway's Postgres | none | private |
| `temporal-ui` | `docker/temporal-ui.Dockerfile` | `railway/temporal-ui.toml` | `temporal-admin.sofact.dev` (Cloudflare Access; only while needed, Not built yet) |

Every image runs with `FACT_ENV=production`, which reads `fact.production.yaml` over `fact.yaml`: data in `/data`,
Temporal and the API on Railway's private network (`temporal.railway.internal:7236`, Temporal's internal frontend, and `api.railway.internal:8000`),
webhooks on, the runner pools `local` and `docker`, and no project imported from `fact.yaml`. Secrets are
never in a file: they are the Railway service variables listed in step 6. A real environment variable overrides the
YAML (`FACT_*`, `__` for nesting, `fact.yaml`'s header).

The `api` service runs `python -m fact.core.migrate` before each deploy (`preDeployCommand` in `railway.toml`): a
migration that fails stops the deploy, and the running version keeps serving.

CI's `images` job builds both images and runs `scripts/image_smoke.py`: the `api` image migrates and serves `/health`
and the UI on SQLite. To try it by hand (Docker):

```
docker build -f docker/api.Dockerfile -t fact-api .
docker run --rm -p 8000:8000 fact-api            # http://localhost:8000/health, and the UI at /
uv run --no-project python scripts/image_smoke.py fact-api
```

### Not built yet

The hosted pieces below are later tasks. Until they land, the stopgaps in brackets apply; this guide says where.

- **The control worker builds a `docker` project's sandbox images** at load (`fact.worker.generation.serve`), and
  Railway has no Docker: a project on the `docker` pool is refused by the hosted control worker
  (`workflow_load_failed`). [None: projects on the `local` pool load; the `docker` pool needs the build left to the
  runners.]
- **An old version's runs drain without a limit yet** (#243): after a version bump the control worker and the runners
  serve the old version until its last open run ends, however long it waits. [Stop a run left waiting on an old
  version on its run page; its task starts again on the current version.]
- **A runner does not join with its pool token yet**: `fact runner` has no `--api` or `--token`, and it reads projects
  and asks for its Temporal JWT and GitHub tokens with the factory's credential. [The PC's runner uses the service
  token from its `.env`, step 12; it holds no GitHub App key.]
- **fact's authorizer allows a worker JWT only to poll and complete activities**: a runner's other Temporal calls
  (reading a version's drainage, describing a run when a slot frees) are refused through the public frontend, so a
  runner there serves runs but logs those refusals. [None yet: the authorizer's list grows with them.]
- **Temporal's UI does not check who is asking**: Cloudflare Access guards only the requests that go through
  Cloudflare. Railway's edge routes by Host and SNI, so a request sent straight to it for `temporal-admin.sofact.dev`
  reaches the UI without signing in, and the UI can terminate or reset runs; `19-cloud.md`'s "Neither is public" does
  not hold yet. The fix is a Cloudflare Tunnel to `temporal-ui` on the private network with no Railway domain, or a
  check of the `Cf-Access-Jwt-Assertion` header in front of the UI. [Give `temporal-ui` its custom domain only while
  an admin needs it, step 4, and remove it under **Settings > Networking** afterwards; without one it is private.]

### Upgrading a deployment made before fact's Temporal build (#105)

A deployment whose `temporal` service still runs `temporalio/auto-setup:1.27.2` changes all at once when the commit
with `deploy/temporal/` deploys: `temporal` becomes Temporal 1.32.2 with TLS and the JWT authorizer, `api` and
`control-worker` move to its internal frontend `:7236`, and `fact runner` on the PC is cut off (Not built yet, above).
Do these **before merging** (or before deploying any later commit), in order, or Temporal, and the factory with it, stays
down:

1. **Make the certificate and set the new variables** on `temporal` (`deploy/temporal/README.md`):
   `TEMPORAL_TLS_FRONTEND_CERT_DATA`, `TEMPORAL_TLS_FRONTEND_KEY_DATA` and `TEMPORAL_JWKS_URL`
   (`http://api.railway.internal:8000/api/v1/temporal/jwks`, the API's JWKS, step 6). The new server refuses to start
   without the certificate. The old image ignores them, so the redeploy Railway makes when they change is harmless.
2. **Drain Temporal**: on the Runs page, wait until no run is open, or stop the open ones on their run pages. The
   new server starts on an empty Temporal database (next step), so a run still open there would be lost.
3. **Empty `temporal-db`**: Temporal supports upgrading one minor version at a time, since a release can run data
   migrations the next one expects to be done, and 1.27 to 1.32 skips four. This deploy does not step through them:
   it starts from an empty database. Remove the `temporal` service's deployment (**Deployments > Remove**) so nothing
   holds a connection, then on `temporal-db` (**Data > Query**, or `psql` with its public URL) run
   `DROP DATABASE temporal;` and `DROP DATABASE temporal_visibility;`. Its backups keep the old data.
4. **Merge.** `temporal` starts on the new image: `start.py` creates both databases, their 1.32 schemas and the
   `default` namespace. The scheduled tasks' Schedules come back at the next task-sync pass (`sync`, hourly), and
   their missed fires are not replayed.
5. **Point `temporal-ui` at the internal frontend**: set its `TEMPORAL_ADDRESS` to `temporal.railway.internal:7236`
   (step 6). Do it after the merge: before it, 7236 does not exist.
6. Check the control plane (step 11), then the public frontend from the PC
   (`deploy/temporal/README.md`, Checking it from the PC).

From then on, take Temporal's server one minor version at a time (`deploy/temporal/server/go.mod` and the
`admin-tools` tag in `docker/temporal.Dockerfile` together), deploying each before the next.

## 1. Before you start

- Accounts: Railway (a plan with cron jobs, volumes and TCP proxies), Supabase (Pro: backups and the session pooler),
  Resend, Cloudflare with the `sofact.dev` zone, admin of the fact GitHub App and of the GitHub repositories it
  serves.
- Generate three secrets and keep them in your password manager (`python -c "import secrets;
  print(secrets.token_urlsafe(48))"`, once for each):
  - the **session secret**, `FACT_SESSION_SECRET`: signs the UI's session cookie; rotating it signs everyone out;
  - the **service token**, `FACT_SERVICE_TOKEN`: the `service` credential the control worker and the task sync send
    to the API (`fact.api.auth`); anyone holding it can do what they do, so never put it in the UI or a log;
  - the **webhook secret**, `FACT_GITHUB_WEBHOOK_SECRET`: signs the GitHub App's deliveries.
- Generate the **Temporal JWT key**, `FACT_TEMPORAL_JWT_KEY`, the RSA key the API signs runners' Temporal JWTs with
  (its public half is the JWKS Temporal trusts, `GET /api/v1/temporal/jwks`): `uv run python -c "from
  cryptography.hazmat.primitives import serialization as s; from cryptography.hazmat.primitives.asymmetric import rsa;
  print(rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(s.Encoding.PEM,
  s.PrivateFormat.PKCS8, s.NoEncryption()).decode())"`. Replacing it is a redeploy of `api`: runners ask for a new JWT
  within minutes, and Temporal reads the JWKS again.
- The GitHub App's private key (a `.pem` from the App's settings, **Private keys**) and its App ID.

## 2. The Supabase project

1. Create a project (Pro plan) in the region nearest Railway's, with a strong database password. Note its reference
   `<ref>` (the project URL is `https://<ref>.supabase.co`).
2. **Connect > Session pooler**: copy the URI, `postgresql://postgres.<ref>:<password>@<pooler host>:5432/postgres`.
   It is `FACT_DATABASE_URL` (fact switches the driver to asyncpg itself). Use the session pooler, never the direct
   connection: Railway has no outbound IPv6, and the direct connection is IPv6 only. The transaction pooler (port
   6543) breaks the scheduler's advisory locks.
3. **Project Settings > API Keys**: copy the publishable (or legacy `anon`) key, `VITE_SUPABASE_PUBLISHABLE_KEY`.

### Artifacts: Supabase Storage

Hosted, logs and transcripts are kept in Supabase Storage through its S3 API (`docs/spec/19-cloud.md`, Credentials
stay where they belong). Runners never get these keys: they upload and download through presigned URLs the API issues
for their own runs.

1. **Storage > New bucket**: `artifacts`, private.
2. **Storage > Settings > S3 Connection**: copy the endpoint and region, and create an **S3 access key**. They are the
   `api` service's `FACT_ARTIFACT_STORE__S3__*` variables (step 6), set on the API only.

Without them the API keeps artifacts in `<data_dir>/artifacts` (the `api` volume), as `fact dev` does. Existing
artifacts are not moved.

### Signing keys

fact accepts only asymmetrically signed JWTs (`ES256` or `RS256`), verified with the public keys Supabase publishes at
`https://<ref>.supabase.co/auth/v1/.well-known/jwks.json`; it never holds a shared JWT secret.

- **Project Settings > JWT Keys**: if the project still signs with the legacy shared secret, create an asymmetric
  signing key (ECC P-256 recommended), wait until the JWKS lists it, then rotate to it.

### Sign-in: sign-ups off

People sign in to the hosted UI with Supabase Auth, with GitHub or an email link. The UI sends the Supabase access
token once to `POST /api/v1/auth/session`; the API verifies it against the project's JWKS (signature, issuer
`https://<ref>.supabase.co/auth/v1`, audience `authenticated`, expiry) and sets its own session cookie, which every later
call and stream uses. Signing out (the header's **Sign out**) clears that cookie and ends the Supabase session.

**Accounts are created only on the Supabase dashboard.** Sign-ups are off, so the accounts that exist are the
allowlist; the UI never creates one (the email link is sent with `shouldCreateUser: false`).

- **Authentication > Sign In / Providers**: turn off **Allow new users to sign up**. Keep **Confirm email** on.
- **Email** provider: enabled (it sends the sign-in links).
- **GitHub** provider: enabled, with the client ID and a client secret of the fact GitHub App (its **General** page,
  **Client secrets > Generate**; step 5 sets its callback URL), or of a separate GitHub OAuth App whose **Authorization
  callback URL** is the same. With sign-ups off, a GitHub sign-in only works for an account that already exists with
  the same email address.
- **Authentication > URL Configuration**: **Site URL** `https://app.sofact.dev` (the UI's origin), and add
  `https://app.sofact.dev/login**` to the **Redirect URLs**, since the login page sends Supabase back to itself.

## 3. Email through Resend's SMTP

Supabase's built-in email is rate-limited and for testing only, so its emails go through Resend:

1. In Resend, add the domain `sofact.dev` and create, in Cloudflare (**DNS > Records**), the records Resend lists (DNS
   only, not proxied); wait until Resend shows the domain verified.
2. Create a Resend API key with **Sending access** only.
3. Supabase, **Authentication > Emails > SMTP Settings**: enable custom SMTP with host `smtp.resend.com`, port `465`,
   username `resend`, password the Resend API key, sender address such as `no-reply@sofact.dev` and sender name
   `fact`.
4. Optionally edit the **Magic Link** template under **Authentication > Emails > Templates**.

## 4. The Railway project

1. Create a project `fact`, environment `production`, and connect the GitHub repository `Kahncode/fact` (branch
   `main`). In each service from the repository, turn on **Wait for CI** so a red `main` never deploys.
2. **temporal-db**: **New > Database > PostgreSQL**, named `temporal-db`. Turn its backups on (**Backups**, daily).
   Nothing but `temporal` uses it, and it holds every run in flight.
3. **temporal**: **New > GitHub repo**, named `temporal`; **Settings > Config-as-code**: `railway/temporal.toml` (the
   image builds Temporal with fact's authorizer, so not the stock `temporalio/server`). Make its certificate and set its
   variables first (`deploy/temporal/README.md`): it refuses to start without them. No public domain. Under **Settings > Networking**, add a **TCP proxy** to port `7233` only
   when you reach step 12, and note its `<host>:<port>`.
4. **temporal-ui**: from the repository, named `temporal-ui`, config `railway/temporal-ui.toml`, its variables;
   **Networking > Custom domain** `temporal-admin.sofact.dev`, target port `8080`, only while an admin needs the UI:
   Access alone does not guard it yet (Not built yet, above).
5. **api**: from the repository, named `api` (the private host `api.railway.internal` comes from this name), config
   `railway.toml` (the default); its variables; **Volume** mounted at `/data`; **Networking > Custom domain**
   `app.sofact.dev`, target port `8000`. One replica to start.
6. **control-worker**: from the repository, named `control-worker`, config `railway/control-worker.toml`; its
   variables. No domain. One replica to start; more are safe.
7. **sync**: from the repository, named `sync`, config `railway/sync.toml` (the cron schedule `0 * * * *` is in it);
   its variables. No domain.

Deploy in this order, each once the previous one is up: `temporal-db`, `temporal` (its log ends with the `default`
namespace registered), `temporal-ui`, `api` (the pre-deploy migrations, then `/health` answers), `control-worker`
(`worker_started` in its log), `sync` (its first pass at the next full hour; **Run now** on the cron to try it).

## 5. The GitHub App

In the App's settings (**Settings > Developer settings > GitHub Apps > the App > General**):

1. **Callback URL**: `https://<ref>.supabase.co/auth/v1/callback` (only when the App is Supabase's GitHub provider,
   step 2). Leave **Request user authorization (OAuth) during installation** off.
2. **Webhook**: active, **Webhook URL** `https://app.sofact.dev/api/v1/github/webhook`, **Secret** the webhook secret
   (step 1). Keep the events of `docs/spec/12-integrations.md` (GitHub App) subscribed.
3. Check the App is installed on every repository the projects use.

Hosted, the deliveries keep the task mirror current and wake waiting runs (`docs/spec/19-cloud.md`, Webhooks); GitHub
stays the state, and the task sync and the runs' polls stay as slow fallbacks. `github_webhooks` is on in
`fact.production.yaml`: the API accepts deliveries, and runs started poll at the fallback intervals. A delivery whose
signature does not match is refused (401). GitHub does not redeliver a failed delivery by itself: **Advanced > Recent
Deliveries** redelivers one with the same delivery id. A delivery the API never received, or one whose handling failed
(GitHub or Temporal was down: the API forgets its id, `webhook_failed` in its log), is handled again; one already handled
does nothing. The task sync prunes the delivery ids older than 30 days. **Recent Deliveries** shows the ping answered
`202` once the `api` service is up.

## 6. Service variables

Set them under each service's **Variables**. `${{service.VAR}}` is Railway's reference to another service's variable,
so a secret is typed once, on `api`.

### `temporal-db`

Railway's Postgres sets its own (`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE`, ...): nothing to add.

### `temporal`

The database, the namespace, the frontend certificate and the JWKS: the table in `deploy/temporal/README.md`, which also
says how to make the certificate.

### `temporal-ui`

| Variable | Value |
| --- | --- |
| `TEMPORAL_ADDRESS` | `temporal.railway.internal:7236` (the internal frontend) |
| `TEMPORAL_UI_PORT` | `8080` |

### `api`

| Variable | Value |
| --- | --- |
| `PORT` | `8000`: the port Railway runs the `/health` healthcheck on (`railway.toml`). Railway picks one itself unless it is set, and the API binds a fixed 8000 (`fact.production.yaml`), so without it the first deploy's healthcheck fails |
| `FACT_DATABASE_URL` | the Supabase session pooler URI (step 2) |
| `FACT_SUPABASE__URL` | `https://<ref>.supabase.co`; the JWKS URL and the issuer derive from it |
| `FACT_SESSION_SECRET` | the session secret (step 1); the API refuses to start with `FACT_SUPABASE__URL` but without it |
| `FACT_SERVICE_TOKEN` | the service token (step 1) |
| `FACT_GITHUB_APP_ID` | the App ID |
| `FACT_GITHUB_APP_PRIVATE_KEY` | the App's private key: the whole PEM (on several lines, or on one with `\n`) |
| `FACT_GITHUB_WEBHOOK_SECRET` | the webhook secret (step 1) |
| `FACT_TEMPORAL_JWT_KEY` | the Temporal JWT key (step 1): the whole PEM (on several lines, or on one with `\n`) |
| `FACT_TEMPORAL__JWT_LIFETIME` | optional, default `PT10M`: how long a runner's Temporal JWT is valid |
| `FACT_ARTIFACT_STORE__S3__ENDPOINT_URL` | `https://<ref>.supabase.co/storage/v1/s3` (step 2, Artifacts) |
| `FACT_ARTIFACT_STORE__S3__REGION` | the project's region, such as `eu-central-1` |
| `FACT_ARTIFACT_STORE__S3__BUCKET` | `artifacts` |
| `FACT_ARTIFACT_STORE__S3__ACCESS_KEY_ID` | the S3 access key id |
| `FACT_ARTIFACT_STORE__S3__SECRET_ACCESS_KEY` | its secret |
| `VITE_SUPABASE_URL` | `https://<ref>.supabase.co` (a build argument: the UI is built with it) |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | the publishable key (step 2; a build argument, public) |
| `FACT_SUPABASE__AUDIENCE` | optional, default `authenticated` |
| `FACT_LOG_LEVEL` | optional, default `INFO` |

The image has no `.git`, so it records the commit it is built from as `FACT_FACTORY_SHA` from the build argument
`RAILWAY_GIT_COMMIT_SHA`, which Railway passes to every build: `GET /api/v1/version` names it, and the control worker
and the PC's runner follow it. Nothing to set; `factory_sha` `unknown` there means the build did not get it, and the
control worker waits. The UI's brand images are in git LFS, which Railway's checkout leaves out: the image's `lfs` stage
fetches them from GitHub (`deploy/api/lfs_fetch.py`).

A UI built without the two `VITE_` values has no Supabase sign-in: its login page asks for the one-time link `fact dev`
prints, which the hosted API never makes. Change one, then redeploy: it is baked in at build time.

### `control-worker`

| Variable | Value |
| --- | --- |
| `FACT_SERVICE_TOKEN` | `${{api.FACT_SERVICE_TOKEN}}` |
| `FACT_GITHUB_APP_ID` | `${{api.FACT_GITHUB_APP_ID}}` |
| `FACT_GITHUB_APP_PRIVATE_KEY` | `${{api.FACT_GITHUB_APP_PRIVATE_KEY}}` |

It reaches Temporal and the API on the private network (`fact.production.yaml`) and never the database. Its image is a
supervisor (`fact control`) that follows the API's version (`GET /api/v1/version`, every minute): it clones fact from
`upgrade.repository` into `/data`, syncs each version it serves there with uv and runs its control worker; at its own
start it serves every older version that still has open runs too. A version bump redeploys only the API. Once the
new version is current, the control worker stops each run an older version holds in a long wait (a gate, a question,
a review, a usage pause) and starts its task again on the new one; a run still open on an older version
`upgrade.drain_limit` (2 h) after that version stopped being current is restarted the same way, and one not stopped
within `upgrade.stop_limit` (10 min) is terminated and restarted (`fact.cli.cloud_upgrade`). The scheduler stays on.

### `sync`

| Variable | Value |
| --- | --- |
| `FACT_DATABASE_URL` | `${{api.FACT_DATABASE_URL}}` |
| `FACT_SERVICE_TOKEN` | `${{api.FACT_SERVICE_TOKEN}}` (it forwards its change hints to the API's `/stream`) |
| `FACT_GITHUB_APP_ID` | `${{api.FACT_GITHUB_APP_ID}}` |
| `FACT_GITHUB_APP_PRIVATE_KEY` | `${{api.FACT_GITHUB_APP_PRIVATE_KEY}}` |

A pass stops itself after 55 minutes (`task_sync.max_seconds`), so two hourly passes never overlap.

## 7. Cloudflare: DNS and Access

**DNS** (**sofact.dev > DNS > Records**):

| Name | Type | Target | Proxy |
| --- | --- | --- | --- |
| `app` | CNAME | the target Railway shows for the `api` custom domain | proxied |
| `temporal-admin` | CNAME | the target Railway shows for the `temporal-ui` custom domain | proxied |
| `temporal` | CNAME | the `temporal` TCP proxy's host (step 12) | DNS only: Cloudflare's proxy does not pass raw TCP |

Add the `TXT` records Railway asks for to verify each custom domain. Set **SSL/TLS > Overview** to **Full (strict)**:
Railway serves its own certificates.

**Access for `temporal-admin.sofact.dev`** (**Zero Trust**):

1. **Settings > Authentication**: add **GitHub** as a login method, and keep **One-time PIN** (email codes).
2. **Access > Applications > Add an application > Self-hosted**: name `temporal-admin`, domain
   `temporal-admin.sofact.dev`, session 24 hours, the GitHub and One-time PIN login methods.
3. A policy **Allow** with **Include > Emails** listing the admins' addresses, and nothing else.
4. Open `https://temporal-admin.sofact.dev` in a private window: Cloudflare asks you to sign in before Temporal's UI
   shows.

## 8. Accounts and signing in

1. Supabase, **Authentication > Users > Add user > Send invitation** (or **Create new user** with **Auto Confirm
   User**): enter the person's email address. In M5 every account is an admin.
2. Open `https://app.sofact.dev/login` and sign in with an email link to that address, or with GitHub if the GitHub
   account's email is the same. Signed out, every page sends you there.
3. To remove someone, delete the user there. A session cookie the API already set stays valid until it expires (30
   days), or until `FACT_SESSION_SECRET` is rotated, which signs everyone out.

## 9. The first project

**New project** in the UI: pick the project's home repository; fact checks the App reaches it and its
`.fact/project.yaml` parses. Its `runner_pool` must be a pool of `fact.production.yaml` (`local` or `docker`), and
until the control worker leaves sandbox images to the runners, `local` (Not built yet, above). Then, in its Settings
tab, **Sync labels** creates fact's labels on its task repository.

## 10. The first pool token

Skip this step for now: nothing uses a pool token yet (Not built yet, above), and step 12 joins with the service token.
Once runners join with one, create it through the API (there is no page for it): its route is a `user` route, so the
service token is accepted. For the pool the project runs on, named after the machine (`pc`):

```
uv run python -c "import httpx, os; print(httpx.post('https://app.sofact.dev/api/v1/pools/<pool>/tokens', json={'name': 'pc'}, headers={'Authorization': 'Bearer ' + os.environ['FACT_SERVICE_TOKEN']}).json())"
```

The answer's `token` is shown only this once: keep it in your password manager. `GET /api/v1/pools` lists each pool's
tokens; if one leaks, `DELETE /api/v1/pools/<pool>/tokens/<id>` revokes it.

## 11. Check the control plane

- `https://app.sofact.dev/health` answers `{"status":"ok"}`, and the UI loads signed in.
- `temporal-admin.sofact.dev` lists the `default` namespace; **Workers** on the task queue `wf-<project>` shows the
  control worker.
- The `control-worker` log shows `worker_started`, and no `workflow_load_failed` for the project.
- The `sync` cron's last run ended `task_sync_done` (or start it with **Run now**).

## 12. Connecting `fact runner` from the PC

The runner runs every workspace activity (clones, checks, agent sessions) on your PC. It opens outbound connections
only: the API over HTTPS, and Temporal over the TCP proxy.

1. On the `temporal` service, add the TCP proxy to port `7233` (step 4) and point the `temporal` CNAME at its host
   (step 7). It serves TLS and refuses a call without a valid JWT (`deploy/temporal/README.md`, which checks it): the
   runner pins fact's CA and asks the API for a JWT it refreshes before it expires.
2. Clone fact into a folder of its own (not the checkout you develop in): `git clone
   https://github.com/Kahncode/fact fact-runner`, `cd fact-runner`, `uv sync --locked`. Any commit will do: `fact
   runner` follows the API's version, fetching each version it runs into its own pin under `FACT_DATA_DIR`.
3. Its `.env` (git-ignored):

   | Variable | Value |
   | --- | --- |
   | `FACT_API__URL` | `https://app.sofact.dev` |
   | `FACT_TEMPORAL__ADDRESS` | `temporal.sofact.dev:<the TCP proxy's port>` |
   | `FACT_TEMPORAL__TLS` | `true` |
   | `FACT_TEMPORAL__CA_CERT` | the path of fact's CA certificate, `ca.pem` (`deploy/temporal/README.md`), on the PC |
   | `FACT_TEMPORAL__SERVER_NAME` | `temporal.sofact.dev` |
   | `FACT_TEMPORAL__JWT` | `true`: the runner asks the API for its Temporal JWT and refreshes it |
   | `FACT_SERVICE_TOKEN` | the service token (stopgap until the runner joins with its pool token) |
   | `CLAUDE_CODE_OAUTH_TOKEN` | `claude setup-token`'s token, for the `docker` pool's agent sessions |
   | `FACT_DATA_DIR` | a folder of its own, such as `~/.fact-runner`, so a local `fact dev` keeps its own data |

   It keeps `FACT_ENV` unset (`local`): the runner reads `fact.yaml`, whose pools are the hosted ones by name. It
   needs no GitHub App key: every token its commands need comes from the API, narrowed to the run's repositories.
4. Start Docker Desktop for the `docker` pool, then `uv run fact runner --pool <pool>`. It prints the API and the
   Temporal address it uses, pins the API's version (and each older one with open runs) and runs its runner; Temporal's
   UI then shows it polling `runner-<pool>`.
5. Nothing to do on a deploy: within a minute of the API running a new version, the runner starts that version next to
   the one it runs, and the old one stops once Temporal reports its runs drained (`19-cloud.md`, Upgrades). Leave it on.

A first run: **Run now** on a task of the project (its Tasks tab); its run page shows the steps the runner runs.
