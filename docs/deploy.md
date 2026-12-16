# Deploying fact

How to set up the hosted factory (`docs/spec/19-cloud.md`): the control plane on Railway, the factory DB and sign-in on
Supabase, email through Resend, DNS and admin access through Cloudflare, and the runner on your PC. Follow the steps in
order. The Railway project is declared in `.railway/railway.py` (Railway's Infrastructure as Code), set up from your
PC and then changed and deployed by CI: a version bump of `main` deploys the API (§4, Deploys).

## What gets deployed

| Railway service | Built from | Public at |
| --- | --- | --- |
| `api` | `docker/api.Dockerfile` (the API and the built UI) | `app.sofact.dev` for browsers and `api.sofact.dev` for the webhook, runners and CI (both Cloudflare proxied) |
| `control-worker` | `docker/control-worker.Dockerfile` | private |
| `sync` | `docker/api.Dockerfile` (cron, hourly) | private |
| `temporal` | `docker/temporal.Dockerfile` (Temporal server) | TCP proxy, `temporal.sofact.dev` (DNS only), only while a runner connects |
| `temporal-db` | Railway's Postgres | private |
| `temporal-ui` | `docker/temporal-ui.Dockerfile` (Temporal's Web UI) | private: only through the Cloudflare Tunnel, `temporal-admin.sofact.dev` behind Cloudflare Access (§7) |
| `cloudflared` | `docker/cloudflared.Dockerfile` (the Cloudflare Tunnel) | private: it dials out to Cloudflare |

The demo (`demo.sofact.dev`, `docker/demo.Dockerfile`) is one service in a Railway environment of its own, `demo`,
deployed by hand and not in `.railway/railway.py`: The demo, at the end of this guide.

Every service, its build, start and pre-deploy commands, healthcheck, cron, volume, domain, private host, TCP proxy and
variables is in `.railway/railway.py`; only secret values live in Railway (step 6). `temporal-ui` and `cloudflared`
have no Railway domain and no TCP proxy: Railway's edge routes by Host and SNI, so a request sent straight to a Railway
domain would reach Temporal's UI around Cloudflare Access, and the UI can terminate or reset runs. The Tunnel is the
only way in.

Every image runs with `FACT_ENV=production`, which reads `fact.production.yaml` over `fact.yaml`: data in `/data`,
Temporal and the API on Railway's private network (`temporal.railway.internal:7236`, Temporal's internal frontend, and `api.railway.internal:8000`),
webhooks on, the factory's own pool `docker` (`_factory/docker`; how a runner runs it is the runner's own), and no project imported from `fact.yaml`. Secrets are
never in a file: they are the Railway service variables listed in step 6. A real environment variable overrides the
YAML (`FACT_*`, `__` for nesting, `fact.yaml`'s header).

The `api` service runs `python -m fact.core.migrate` before each deploy (its `preDeploy` in `.railway/railway.py`): a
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

- **No gate on a sandbox image that does not build** (#355, sandbox registry): each runner builds its own images, so
  a runner whose build passes can make a version current whose Dockerfile fails on another runner of the project; the
  runner that failed notifies it (`error`), and that version's runs there wait until a fixed one is current. [Build `.fact/sandboxes/` in the project's
  CI before merging.]
- **An old version's runs drain without a limit yet** (#243): after a version bump the control worker and the runners
  serve the old version until its last open run ends, however long it waits. [Stop a run left waiting on an old
  version on its run page; its task starts again on the current version.]
- **fact's authorizer allows a worker JWT only to poll and complete activities**: a runner's other Temporal calls
  (reading a version's drainage, describing a run when a slot frees) are refused through the public frontend, so a
  runner there serves runs but logs those refusals. [None yet: the authorizer's list grows with them.]

## 1. Before you start

- Accounts: Railway (a plan with cron jobs, volumes and TCP proxies), Supabase (Pro: backups and the session pooler),
  Resend, Cloudflare with the `sofact.dev` zone, admin of the fact GitHub App and of the GitHub repositories it
  serves.
- Tools on the PC: the Railway CLI (`npm i -g @railway/cli`, 5.77 or later: `railway config` is the IaC command) and
  this repository with `uv sync`.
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
3. **Project Settings > API Keys**: copy the publishable (or legacy `anon`) key, `FACT_SUPABASE__PUBLISHABLE_KEY`
   (`VITE_SUPABASE_PUBLISHABLE_KEY`, the UI's build argument, references it in `.railway/railway.py`). The API sends it when it reads a signing-in account's GitHub identity from Supabase Auth
   (`/auth/v1/user`, the account's `identities`, which the person cannot write): without it Supabase refuses that read,
   so a GitHub account gets no role (and no session unless it is a factory admin).
4. **Database > Backups**: the day after the project is created, check that a daily backup is listed (Pro keeps
   7). It is the factory's one backup (Backup and recovery, below); nothing else needs turning on.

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

The project is code: `.railway/railway.py` declares every service, its build and variables, and the Railway CLI makes
the environment match it. Run it through `scripts/railway_config.py`, which hands the CLI this repository's
`railway-sdk` (the `deploy` dependency group); anything after the script's name goes to `railway config`.

1. **Create the project**: `railway login`, then `railway init --name fact` (or **New Project > Empty project** on the
   dashboard); its environment is `production`. Install Railway's GitHub App on `Kahncode/fact` (**Account Settings >
   Integrations**), so its services can build from the repository.
2. **Link this checkout**: `railway link --project fact --environment production`.
3. **Plan**: `uv run --group deploy python scripts/railway_config.py plan`. It changes nothing and lists what an apply
   would create, change and delete. Read every `Delete` line: whatever the file leaves out, an apply deletes (a
   service, a volume, a variable).
4. **Apply**: `uv run --group deploy python scripts/railway_config.py apply`. It creates `temporal-db` and its volume,
   `temporal`, `api` with its `/data` volume, `control-worker`, the `sync` cron, `temporal-ui` and `cloudflared`, each
   built from its Dockerfile in the repository. The file is configuration only: it names no branch and no commit, so an apply deploys no code.
   Railway refuses to create a GitHub source with no branch, so a service the project does not have yet is declared
   with `from_repository(..., first_deploy=True)`: its source names `main` (Wait for CI, watch paths on its Dockerfile
   only) until the apply that creates it has run; a later PR drops `first_deploy` and its apply removes the trigger.
   Railway does not register a custom domain from its configuration (the plan fails on one it does not know): add
   `app.sofact.dev` and `api.sofact.dev` (port 8000) on the `api` service's **Settings > Networking** first, then the
   file's `domains` match them. No service has a branch trigger, so a push deploys nothing
   by itself (Deploys, below). Deploy each service once at a commit of `main`: `railway redeploy --service <service>
   --commit <sha> --yes` for `temporal`, `api`, `sync`, `control-worker`, `temporal-ui` and `cloudflared`; from then
   on CI's `deploy` job does it.
5. **Set the secrets** (step 6): the file declares each with `preserve()`, so an apply keeps the value Railway holds and
   never sees it. Set them on the dashboard (**Variables**; the PEMs on several lines) or with `railway variables
   --service <service> --set "NAME=value"`. Each change redeploys the service. `temporal` refuses to start until its
   certificate is set, `api` until its database URL is, and `cloudflared` until its tunnel token is (§7): their first
   deploys fail, which is expected.
6. **temporal-db**: turn on Railway's daily backups (**Backups**, daily) and nothing more: no other schedule, no
   copy elsewhere. Nothing but `temporal` uses it; it holds the runs in flight, but recovery never depends on it (Backup
   and recovery, below): an empty one is fine, and a backup only spares the restart of the runs in flight after a disk
   fault.

Once the variables are set the services come up in this order by themselves: `temporal-db`, `temporal` (its log ends
with the `default` namespace registered), `api` (the pre-deploy migrations, then `/health` answers), `control-worker`
(`worker_started` in its log), `sync` (its first pass at the next full hour; **Run now** on the cron to try it).

**Deploys** (`docs/spec/19-cloud.md`, Upgrades; until 1.0, a version bump is a deploy): CI's `deploy` job runs on a
push to `main` that moves the version in the root `pyproject.toml` (a patch included; `scripts/deploy_changes.py`
compares it with the commit before the push), once every CI job but the Windows tests (`test-windows`) is green (a Windows-only failure
turns `main` red but never holds a deploy). It applies `.railway/railway.py`, then deploys the pushed commit
(`railway redeploy --commit`, `scripts/railway_deploy.py`) to `api` and `sync`, and to `control-worker`, `temporal`,
`temporal-ui` and `cloudflared` only when what their image is built from changed since the commit the API runs (`IMAGE_SOURCES`); Railway builds it
(passing it as `RAILWAY_GIT_COMMIT_SHA`) and `api` runs its migrations before taking traffic; the job ends once the API
runs it. The apply alone deploys nothing: Railway's IaC holds configuration, never a commit to run (until 13 Dec 2026
the file named one, which an apply never moved, and no deploy landed after 1 Dec). A push that keeps the version (a spec push from planning, say) deploys nothing, and neither does a red
CI: once the red job is fixed, re-run the bump's failed jobs (**Re-run failed jobs** on its CI run), as the fix that
follows keeps the version and deploys nothing. Deploys never overlap (one concurrency group, `railway-production`, with
`railway-apply`). GitHub keeps one job of the group pending and cancels it when another queues, so whichever job of the
group runs also deploys the newest version bump whose deploy was canceled with the rest of its CI green: a canceled
deploy is never lost. A commit older than the one the API runs is skipped, so pushes deploy in order. The control
worker follows the API's version by itself (M5.4): its image is redeployed only when the supervisor changed.
Nothing else deploys but the `Deploy` workflow (Deploying by hand, below). CI holds the `RAILWAY_TOKEN` secret, a Railway
project token for `production`, in the GitHub environment `production`: the jobs that reach Railway run in it, and
its deployment branch rule admits `main` only, so no PR's code ever runs with it. The `Railway plan` workflow runs a
PR's own `.railway/railway.py`, so it has its own environment, `railway-plan`, with its own copy of the secret and the
owner as required reviewer: its job waits for **Review deployments > Approve** on the PR's checks once you have read
the change (decided 3 Dec 2026, #516).

**Deploying by hand** (going back to an older version, or a commit that kept the version): on GitHub, **Actions >
Deploy > Run workflow**, from `main`, with the environment and the commit's SHA (`.github/workflows/deploy.yaml`,
`scripts/manual_deploy.py`). It works while the API is down. It deploys the services CI's deploy would, in the same
concurrency group, and ends once the API runs the commit; the control worker and the runners follow within a minute or
so. It never applies `.railway/`: the configuration stays `main`'s. It refuses:

- a commit that is not on `main`, or whose CI on `main` was not green (a push of only docs has no CI run);
- a commit missing a migration the running version has: there are no downgrades. Fix forward, or restore the database;
- a commit with a lower `API_COMPAT`, unless you tick **Deploy even if API_COMPAT goes back**: the older API may refuse
  the workers still finishing runs on the newer version. Stop the open runs first (Kill switch).

Going back does not hold: the next version bump of `main` deploys over it, and a `railway-apply` may deploy a newer
bump whose deploy was canceled. Revert the bad change on `main` before the next bump.

`production` is the only environment today. To add one: a GitHub environment of its name, admitting `main` only, whose
`RAILWAY_TOKEN` secret is a Railway project token of that environment; its API's version URL in `VERSION_URLS`
(`scripts/railway_config.py`); and its name in the workflow's `environment` options.

**Changing the project**: edit `.railway/railway.py` in a PR. The `Railway plan` workflow, once you approve its job,
comments the plan on the PR (`railwayapp/config`), and once the PR is merged and CI is green, CI's `railway-apply` job applies that plan as
reviewed; a push that also moves the version applies the file with its deploy instead, once. A plan pins the
environment as it was: when a deploy or another apply lands first, the apply fails and the PR needs a fresh plan (push
to it again). A change pushed to `main` without a PR has no plan and is not applied. Afterwards
`scripts/railway_config.py plan` reports the configuration up to date. A change made on the dashboard is drift: the
next plan lists it and the next apply reverts it, so settings never change there (secret values aside). Temporal's TCP
proxy, for example, is `TEMPORAL_PUBLIC = True` and an apply (step 12). Turning it off again is `TEMPORAL_PUBLIC =
False`, but the first applies did not remove a proxy that was there: delete it under the service's **Settings >
Networking** too, then check the plan is up to date.

Never rename a service: its private host is its name (`api.railway.internal`, `temporal.railway.internal`), which
`fact.production.yaml` names. The file sets no private name of its own: Railway does not report the default back, so
the plan would never settle.

Don't create services from Railway's templates (its Temporal and Postgres templates): they add variables fact does not
read (`DBNAME`, `VISIBILITY_DBNAME`, which `deploy/temporal/start.py` would then take as the database names), a public
TCP proxy on Postgres and one on Temporal's port 7233. A project made from one gets them removed by the first apply:
check that its plan deletes them.

## 5. The GitHub App

In the App's settings (**Settings > Developer settings > GitHub Apps > the App > General**):

1. **Callback URL**: `https://<ref>.supabase.co/auth/v1/callback` (only when the App is Supabase's GitHub provider,
   step 2). Leave **Request user authorization (OAuth) during installation** off.
2. **Webhook**: active, **Webhook URL** `https://api.sofact.dev/api/v1/github/webhook`, **Secret** the webhook secret
   (step 1). Keep the events of `docs/spec/12-integrations.md` (GitHub App) subscribed.
3. **Permissions & events > Account permissions**: **Email addresses** read-only. Supabase's GitHub sign-in reads the
   account's email address through the App, and without it every GitHub sign-in fails. Changing a permission asks each
   installation to accept it again (the App's **Install App** page).
4. **Permissions & events > Organization permissions**: **Members** read-only, then subscribe to the **Member**,
   **Membership**, **Team** and **Team add** events (GitHub offers them only with that permission). They tell fact a
   collaborator or a team changed on a repository, and fact reads that person's role again at once
   (`fact.api.project_access`; a removal deletes the role before anything else). A person's role itself is read from
   their permission on the project's home (`GET /repos/{owner}/{repo}/collaborators/{username}/permission`), which
   needs only **Repository permissions > Metadata** read-only, which every App has. On a repository owned by a
   personal account there are no teams, and the Member event is sent all the same.
5. Check the App is installed on every repository the projects use.

Hosted, the deliveries keep the task mirror current and wake waiting runs (`docs/spec/19-cloud.md`, Webhooks); GitHub
stays the state, and the task sync and the runs' polls recover a lost delivery. A `push` to a home's default branch (or
a base's ref) is how the worker notices a `.fact/` change; it still asks each home and base with `git ls-remote` every
`worker.config_fallback_seconds` (300), so a lost push delays a new config version by that much at most. `github_webhooks` is on in
`fact.production.yaml`: the API accepts deliveries; a run's waits poll at the same intervals either way (CI every
30 s, reviews and answers every 60 s), and a delivery only wakes them sooner. A delivery whose
signature does not match is refused (401). GitHub does not redeliver a failed delivery by itself: **Advanced > Recent
Deliveries** redelivers one with the same delivery id. A delivery the API never received, or one whose handling failed
(GitHub or Temporal was down: the API forgets its id, `webhook_failed` in its log), is handled again; one already handled
does nothing. The task sync prunes the delivery ids older than 30 days. **Recent Deliveries** shows the ping answered
`202` once the `api` service is up.

**Check the access permissions:** on the App's **Permissions & events** page, **Members** reads `Read-only` under
Organization permissions and Member, Membership, Team and Team add are ticked; each installation (**Install App**, the
gear) shows no pending permission request. Then add yourself as a collaborator to a test repository (or change your
role) and **Recent Deliveries** lists a `member` delivery answered `202`; the `api` log shows `webhook_access` with your
user in `resolved`. A missing permission shows instead as `access_permission_missing` (an `error` with what to grant)
in the `api` or `sync` log: the person's role stays unresolved, never granted, so they get no new access, and a
`member` or `admin` role not read again within `access.max_age` (6 h) stops counting. The task sync reads again every
role older than `access.ttl` (15 min), so a lost delivery is corrected at its next pass.

## 6. Service variables

`.railway/railway.py` declares every variable. A value that is not a secret is written there; a secret is declared
with `preserve()` and its value set in Railway (step 4, Set the secrets), on `api` only: the other services reference
it (`api.env.<NAME>` in the file, `${{api.<NAME>}}` in Railway). A variable set in Railway but not declared in the file
is deleted by the next apply, so an optional one below is added to the file before it is set.

Never set `FACT_FACTORY_SHA` on Railway: the images take the commit from `RAILWAY_GIT_COMMIT_SHA` (`api`, below), and a
variable would pin every build to one commit.

### `temporal-db`

Railway's Postgres sets its own (`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE`, ...): nothing to add. It has
no TCP proxy: only `temporal` reaches it, on the private network.

### `temporal`

The table in `deploy/temporal/README.md`, all in the file. Only the frontend certificate and its key are set in
Railway (`TEMPORAL_TLS_FRONTEND_CERT_DATA`, `_KEY_DATA`): the README says how to make them. Its JWKS is the API's (`TEMPORAL_JWKS_URL`); until
`FACT_TEMPORAL_JWT_KEY` is set on `api` it is empty, and the public frontend accepts no JWT. `TEMPORAL_RUNNER_WORKFLOWS`
is `true` in the file: a runner's JWT also runs its projects' workflow tasks and control activities in their namespaces.

### `api`

| Variable | Value |
| --- | --- |
| `PORT` | `8000`, in the file: the port Railway runs the `/health` healthcheck on. Railway picks one itself unless it is set, and the API binds a fixed 8000 (`fact.production.yaml`), so without it the first deploy's healthcheck fails |
| `FACT_DATABASE_URL` | the Supabase session pooler URI (step 2) |
| `FACT_SUPABASE__URL` | `https://<ref>.supabase.co`; the JWKS URL and the issuer derive from it |
| `FACT_SUPABASE__PUBLISHABLE_KEY` | the publishable key (step 2): reading a signing-in account's GitHub identity needs it, and the UI's build takes it as `VITE_SUPABASE_PUBLISHABLE_KEY` |
| `FACT_SESSION_SECRET` | the session secret (step 1); the API refuses to start with `FACT_SUPABASE__URL` but without it |
| `FACT_SERVICE_TOKEN` | the service token (step 1) |
| `FACT_GITHUB_APP_ID` | the App ID |
| `FACT_GITHUB_APP_PRIVATE_KEY` | the App's private key: the whole PEM (on several lines, or on one with `\n`) |
| `FACT_GITHUB_WEBHOOK_SECRET` | the webhook secret (step 1) |
| `FACT_TEMPORAL_JWT_KEY` | the Temporal JWT key (step 1): the whole PEM (on several lines, or on one with `\n`) |
| `FACT_TEMPORAL__JWT_LIFETIME` | optional, default `PT10M`: how long a runner's Temporal JWT is valid; add it to the file first |
| `FACT_ARTIFACT_STORE__S3__ENDPOINT_URL` | `https://<ref>.supabase.co/storage/v1/s3` (step 2, Artifacts) |
| `FACT_ARTIFACT_STORE__S3__REGION` | the project's region, such as `eu-central-1` |
| `FACT_ARTIFACT_STORE__S3__BUCKET` | `artifacts` |
| `FACT_ARTIFACT_STORE__S3__ACCESS_KEY_ID` | the S3 access key id |
| `FACT_ARTIFACT_STORE__S3__SECRET_ACCESS_KEY` | its secret |
| `VITE_SUPABASE_URL` | in the file, `${{FACT_SUPABASE__URL}}`: a build argument, the UI is built with it |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | in the file, `${{FACT_SUPABASE__PUBLISHABLE_KEY}}`: a build argument, public |
| `FACT_SUPABASE__AUDIENCE` | optional, default `authenticated`; add it to the file first |
| `FACT_GITHUB_RUNNERS__AUDIENCE` | optional, default `fact`: the audience a GitHub runners job's OIDC token must carry; add it to the file first |
| `FACT_LOG_LEVEL` | optional, default `INFO`; add it to the file first |
| `FACT_SENTRY__DSN` | optional: the Sentry project's DSN (Sentry and PostHog, below); add it to the file first. Without it nothing is sent to Sentry. Public by design: `GET /api/v1/version` answers it, so the runners report there too |
| `SENTRY_AUTH_TOKEN` | optional, a secret: a Sentry organization auth token (Sentry and PostHog, below), a build argument: the UI's build uploads its source maps for the release with it, so the UI's stack traces read as source, and serves none. Add it to the file first, in `API_SECRETS` (`preserve()`), then set it in Railway. Without it the UI builds as before and uploads nothing |
| `FACT_POSTHOG__API_KEY` | optional: the PostHog project's key (Sentry and PostHog, below); add it to the file first. Without it nothing is sent to PostHog and no client is created. Public by design, answered by `GET /api/v1/version`, which configures the UI's pageviews |
| `FACT_POSTHOG__HOST` | optional: PostHog's host, `https://eu.i.posthog.com`; add it to the file first |

`sentry.environment` (`production`) and `sentry.traces_sample_rate` (`0.1`, the share of requests and activities
traced) are in `fact.production.yaml`; `FACT_SENTRY__ENVIRONMENT` and `FACT_SENTRY__TRACES_SAMPLE_RATE` would override
them.

The API holds no harness secret, not even Claude Code's token: a GitHub runners job's credentials are only its run's
Temporal JWT and run token. The secrets a project's harnesses reference (`secret("NAME")` in its `.fact/workflows/`,
`CLAUDE_CODE_OAUTH_TOKEN` for `claude_code()`) are that project's repository Actions secrets, which its runner workflow
(`worker/src/fact/worker/templates/fact-runner.yaml`) passes to the job as `FACT_SECRETS: ${{ toJSON(secrets) }}`.

The image has no `.git`, so it records the commit it is built from as `FACT_FACTORY_SHA` from the build argument
`RAILWAY_GIT_COMMIT_SHA`, which Railway passes to every build: `GET /api/v1/version` names it, and the control worker
and the PC's runner follow it. Nothing to set; `factory_sha` `unknown` there means the build did not get it, and the
control worker waits. The UI's brand images and pencil masks are in git LFS, which Railway's checkout leaves out: the image's
`lfs` stage fetches them from GitHub (`deploy/api/lfs_fetch.py`).

A UI built without the two `VITE_` values has no Supabase sign-in: its login page asks for the one-time link `fact dev`
prints, which the hosted API never makes. Change one, then redeploy: it is baked in at build time.

### `control-worker`

In the file, nothing to set:

| Variable | Value |
| --- | --- |
| `FACT_SERVICE_TOKEN` | `${{api.FACT_SERVICE_TOKEN}}` |
| `FACT_GITHUB_APP_ID` | `${{api.FACT_GITHUB_APP_ID}}` |
| `FACT_GITHUB_APP_PRIVATE_KEY` | `${{api.FACT_GITHUB_APP_PRIVATE_KEY}}` |
| `FACT_SENTRY__DSN` | optional, `${{api.FACT_SENTRY__DSN}}`: its errors to Sentry, and the `control-worker` monitor's check-ins (Sentry and PostHog, below); add it to the file first |

It reaches Temporal and the API on the private network (`fact.production.yaml`) and never the database. Its image is a
supervisor (`fact control`) that follows the API's version (`GET /api/v1/version`, every minute): it clones fact from
`upgrade.repository` into `/data`, syncs each version it serves there with uv and runs its control worker; at its own
start it serves every older version that still has open runs too. It serves the factory's own work alone (`_factory`,
onboarding and AI edit, and `fire_schedule`) and clones no project's home: a project's workflows and control
activities run on its own runners (step 12). A version bump redeploys the API (and `sync`), and the control worker
only when its own image changed (Deploys, §4). Once the
new version is current, the control worker stops each run an older version holds in a long wait (a gate, a question,
a review) and starts its task again on the new one; a run still open on an older version
`upgrade.drain_limit` (2 h) after that version stopped being current is restarted the same way, and one not stopped
within `upgrade.stop_limit` (10 min) is terminated and restarted (`fact.cli.cloud_upgrade`). The scheduler stays on.

### `sync`

In the file, nothing to set:

| Variable | Value |
| --- | --- |
| `FACT_DATABASE_URL` | `${{api.FACT_DATABASE_URL}}` |
| `FACT_SERVICE_TOKEN` | `${{api.FACT_SERVICE_TOKEN}}` (it forwards its change hints to the API's `/stream`) |
| `FACT_GITHUB_APP_ID` | `${{api.FACT_GITHUB_APP_ID}}` |
| `FACT_GITHUB_APP_PRIVATE_KEY` | `${{api.FACT_GITHUB_APP_PRIVATE_KEY}}` |
| `FACT_SENTRY__DSN` | optional, `${{api.FACT_SENTRY__DSN}}`: its errors to Sentry, and the `sync` monitor's check-ins (Sentry and PostHog, below); add it to the file first |
| `FACT_POSTHOG__API_KEY` | optional, `${{api.FACT_POSTHOG__API_KEY}}`: the product events of what the pass records (runs ended, change sets merged after their run) to PostHog (Sentry and PostHog, below); add it to the file first |
| `FACT_POSTHOG__HOST` | optional, `${{api.FACT_POSTHOG__HOST}}`; add it to the file first |

A pass stops itself after 55 minutes (`task_sync.max_seconds`), so two hourly passes never overlap.

### `temporal-ui`

In the file, nothing to set:

| Variable | Value |
| --- | --- |
| `TEMPORAL_ADDRESS` | `temporal.railway.internal:7236`, Temporal's internal frontend: no TLS and no JWT, the private network the trust boundary, as for `api` |
| `TEMPORAL_DEFAULT_NAMESPACE` | `default`, the factory's namespace; the UI lists the projects' `fact-<project>` too |
| `TEMPORAL_UI_PORT` | `8080`, the port the Tunnel's public hostname names (§7) |
| `TEMPORAL_UI_IP` | `::`: Railway's private network is IPv6 |

It has no Railway domain and no TCP proxy: `cloudflared` is the only way in.

### `cloudflared`

| Variable | Value |
| --- | --- |
| `TUNNEL_TOKEN` | the Tunnel's token (§7), set in Railway: `preserve()` in the file |

It runs `cloudflared tunnel --no-autoupdate run`, dialing out to Cloudflare, so it needs no domain and no TCP proxy.
Until `TUNNEL_TOKEN` is set it fails to start, as `temporal` does before its certificate.

### Sentry and PostHog

fact's own bugs go to Sentry, and product analytics to PostHog (`docs/spec/10-observability.md`, Errors, monitors and
alerts, and Product analytics); both are off until their keys are set, and both sit in the EU. Done once, by a person
(the task "Set up Sentry and PostHog"):

1. **Sentry:** create an organization in the EU data region (`de.sentry.io`) and a Python project `fact`. Its DSN
   (**Project Settings > Client Keys**) is `FACT_SENTRY__DSN` on `api`, referenced by `control-worker` and `sync`
   (above). Once deployed, the API, the control worker and the task sync report their unexpected exceptions, each
   tagged with its `run_id`, `request_id`, project and workflow where they apply, with no local variables, bodies or
   headers and every held secret scrubbed; a runner reports fact's own bugs to it too (step 12).
   The web UI reports to the same DSN, which it reads from `GET /api/v1/version`: uncaught errors, unhandled
   rejections and API calls that failed with a 5xx or a network error, each tagged with its method, route and the
   response's `X-Request-ID` (`web/src/lib/error-reports.ts`). For readable stack traces, create an organization
   auth token (**Settings > Developer Settings > Organization Tokens**; it names the organization and its region, and
   may upload source maps and create releases) and set it as `SENTRY_AUTH_TOKEN` on `api` (above): the image's UI
   build uploads the source maps to the project `fact` for the release and keeps them out of the image. A failed
   upload only warns in the build log.
2. **Cron monitors**: nothing to create. The task sync checks in to `sync` at each pass's start and end, and the current
   control worker to `control-worker` every 5 minutes once Temporal answered; each check-in declares its monitor
   (`sync`: hourly, as Railway's cron, late after 10 minutes, at most 60 minutes a pass; `control-worker`: every 5
   minutes, missed after 15), so both appear in **Crons** after the first deploy with the DSN.
3. **Uptime monitor** on the API: **Alerts > Uptime Monitors > Add**, URL `https://api.sofact.dev/health`, method `GET`,
   interval 1 minute, environment `production`. Sentry retries a failure before it calls the API down.
4. **The alert rule**: monitors are the only thing that alerts (no rule on new errors, regressions or spikes). In
   **Alerts > Create Alert**, for the uptime monitor and for each cron monitor (`sync`, `control-worker`), notify the
   factory's admins by email when it goes down and when it recovers; remove the issue alert rule Sentry creates with a
   new project, so a new error emails no one.
5. **PostHog:** create a project in the EU cloud; its project API key is `FACT_POSTHOG__API_KEY` and the host
   `https://eu.i.posthog.com` is `FACT_POSTHOG__HOST`, both on `api`, referenced by `sync` (above). `GET /api/v1/version`
   answers them (`telemetry`) for the UI. In the project's settings: turn on **Cookieless server hash mode** (a signed-out
   viewer of a public project is counted without cookies, and PostHog drops such events otherwise), add the group type
   `project` (**Group analytics**: every event's group is its project's id), and leave autocapture, heatmaps, session
   replay and surveys off (the UI turns them off too). The API and the task sync send the catalog's events
   (`docs/spec/10-observability.md`, Product analytics), each person fact's user id; the UI sends pageviews by route
   template. The app's privacy notice (`/privacy`) says what both services receive.

Then add the variables to `.railway/railway.py`, apply (step 4) and set their values in Railway.

## 7. Cloudflare: DNS and Access

**DNS** (**sofact.dev > DNS > Records**):

| Name | Type | Target | Proxy |
| --- | --- | --- | --- |
| `app` | CNAME | the target Railway shows for the `api` service's `app.sofact.dev` domain | proxied |
| `api` | CNAME | the target Railway shows for the `api` service's `api.sofact.dev` domain (the same as `app`'s) | proxied |
| `temporal` | CNAME | the `temporal` TCP proxy's host (step 12) | DNS only: Cloudflare's proxy does not pass raw TCP |

Add the `TXT` records Railway asks for to verify each custom domain, `app` and `api` alike. Set **SSL/TLS > Overview**
to **Full (strict)**: Railway serves its own certificates.

Both hosts reach the same `api` service. Browsers use `app.sofact.dev`; the GitHub App's webhook (step 5) and the
runners (`FACT_API__URL`, step 12), CI (`scripts/railway_config.py`'s `VERSION_URL`, `railway-plan.yaml`), the pool
token command (step 10) and the health check (step 11) use `api.sofact.dev`. `app.sofact.dev` keeps answering every
client, so a runner still set to it, or a webhook not yet moved, keeps working: move each one by setting the new address
and restarting it (for the webhook, redeliver a recent delivery from the App's **Advanced** tab and check it answers
2xx; for a runner, check its heartbeat in the UI's runner list). The secret and the pool tokens stay.

Turn off **Security > Settings > Browser Integrity Check** and **Security > Bots > Bot Fight Mode** for the zone. Both
answer `403` (error 1010) to clients that are not browsers, and every client of the API but the UI is one: the PC's
runner (httpx), the GitHub App's webhook deliveries, the pool token command (step 10).

Cloudflare caches the UI's static files, `/brand/*.png` included, past a deploy: after a deploy that fixes an image,
purge them (**Caching > Configuration > Purge Cache**, custom purge by URL, or **Purge Everything**).

**Temporal's UI** (`temporal-admin.sofact.dev`, factory admins only) is reached only through a Cloudflare Tunnel to
`temporal-ui`, guarded by Cloudflare Access; neither `temporal-ui` nor `cloudflared` has a Railway domain. In order:

1. **Create the Tunnel**: in Cloudflare Zero Trust, **Networks > Tunnels > Create a tunnel**, type **Cloudflared**,
   named `fact-temporal-ui`. Skip the install step: Railway runs the connector.
2. **Give `cloudflared` its token**: copy the token the install step shows (the string after `--token`, or after
   `cloudflared service install`) into the `cloudflared` service's `TUNNEL_TOKEN` on Railway (**Variables**, or
   `railway variables --service cloudflared --set "TUNNEL_TOKEN=<token>"`). The service redeploys and connects: the
   tunnel shows **Healthy** in Zero Trust. Until then `cloudflared` fails to start, as `temporal` does before its
   certificate.
3. **Add the public hostname**: on the tunnel, **Public Hostname > Add a public hostname**: subdomain `temporal-admin`,
   domain `sofact.dev`, service type `HTTP`, URL `temporal-ui.railway.internal:8080` (that is,
   `http://temporal-ui.railway.internal:8080`). Cloudflare creates the proxied `temporal-admin` CNAME to the tunnel
   itself; delete any older `temporal-admin` record first (one from an earlier setup points at a Railway domain no
   service holds, which answers `Application not found`).
4. **Guard it with Access**: **Access > Applications > Add an application > Self-hosted**, application domain
   `temporal-admin.sofact.dev`, with an **Allow** policy whose rule is **Emails** listing the factory admins'
   addresses, and as login methods GitHub or the **One-time PIN** (an email code).
5. **Check it**: in a private window, `https://temporal-admin.sofact.dev` must ask you to sign in with Access, an
   address outside the policy must be refused, and `curl -sI https://temporal-admin.sofact.dev` must answer a redirect
   to `<team>.cloudflareaccess.com`, never the UI. Once signed in as an admin, the UI lists the `default` namespace.

Every run link fact posts (the PR footer, the issue's "fact started run" comment, follow-up ideas, notifications)
points to the run's page in the UI, `<ui.url>/projects/<project>/runs/<run id>`: `fact.production.yaml` sets
`ui.url: https://app.sofact.dev`, the UI's public origin; without it fact posts no run link. fact never posts a
Temporal link. A run page offers **Open in Temporal** to factory admins alone, as `temporal.ui_url` is set:
`fact.production.yaml` sets it to `https://temporal-admin.sofact.dev`, which works once the Tunnel and Access above
are set up.

## 8. Accounts and signing in

1. Supabase, **Authentication > Users > Add user > Send invitation** (or **Create new user** with **Auto Confirm
   User**): enter the person's email address.
2. A factory admin (who may sign in without GitHub and reaches every project): set the flag in the user's
   `app_metadata`, which only the dashboard can write, never the person: **SQL Editor**,
   `update auth.users set raw_app_meta_data = raw_app_meta_data || '{"factory_admin": true}' where email = '<email>';`.
   It counts from their next sign-in. Anyone else needs a GitHub role on a project's home: `write` or `maintain` makes
   them a `member`, `admin` an `admin`, and `read` a `viewer` when the home is private.
3. Open `https://app.sofact.dev/login` and sign in with GitHub (the GitHub account's email must be the account's), or
   a factory admin with an email link. At sign-in fact reads the person's role on every project from GitHub; an
   account with no role on any project and no admin flag is refused (403) and gets no session. Signed out, every page
   sends you there.
4. To remove someone, delete the user there. A session cookie the API already set stays valid until it expires (30
   days), or until `FACT_SESSION_SECRET` is rotated, which signs everyone out.

## 9. The first project

**New project** in the UI: pick the project's home repository; fact checks the App reaches it and its
`.fact/project.yaml` parses. Its `runner_pool` names one of the pools it declares (`pools`: a name and a cap; how a
runner runs it, `docker` or `local`, is that runner's own, step 12; run `docker`, the PC's runner builds its sandbox
images. The control worker loads nothing of it: the project's workflows
run on its runners (step 12), and its tasks wait (no runner connected) until one of its pools has one. Then, in its Settings
tab, **Sync labels** creates fact's labels on its task repository.

## 10. The first pool tokens

A runner serves exactly the pools it holds a pool token of: the token is its only credential, and the factory's own
credential (the service token) serves no pool. A runner (step 12) needs one per pool it serves: the factory's
own, `_factory/docker` (from `fact.production.yaml`: onboarding and AI edit run there), and the pool each project runs
on (fact's own is `fact/docker`, the `docker` pool its `.fact/project.yaml` declares). A pool is its project's, keyed
`<project>/<pool>`, and a token serves that pool alone. A project's admins make one in its Settings, Runners, and a
factory admin the factory's own in Admin, Pools (`/admin/pools`). Without the UI, use the API: the route is a `user` route, so the service token is accepted. Set `FACT_SERVICE_TOKEN` (from
your password manager) in the shell for these commands only, never in the runner's `.env`. For each pool, named after
the machine (`pc`):

```
uv run python -c "import httpx, os; print(httpx.post('https://api.sofact.dev/api/v1/pools/_factory/docker/tokens', json={'name': 'pc'}, headers={'Authorization': 'Bearer ' + os.environ['FACT_SERVICE_TOKEN']}).json())"
uv run python -c "import httpx, os; print(httpx.post('https://api.sofact.dev/api/v1/pools/fact/docker/tokens', json={'name': 'pc'}, headers={'Authorization': 'Bearer ' + os.environ['FACT_SERVICE_TOKEN']}).json())"
```

Each answer's `token` is shown only this once: keep it in your password manager. `GET /api/v1/pools` lists each pool's
tokens (`GET /api/v1/pools/<project>` a project's); if one leaks, `DELETE /api/v1/pools/<project>/<pool>/tokens/<id>`
revokes it. A project's admins may create and revoke its pools' tokens too. Tokens made before pools were keyed by
project (fact 0.16.0) name a pool no one declares any more: create new ones and revoke those.

## 11. Check the control plane

- `https://api.sofact.dev/health` answers `{"status":"ok"}`, and the UI loads signed in.
- The `temporal` log ends with the `default` namespace registered.
- The `control-worker` log shows `worker_started`, and no `workflow_load_failed` for the project; the first start
  of a project logs `temporal_namespace_registered` for its namespace, `fact-<project>` (each project has its own; the
  API registers it when the project is registered too).
- The `sync` cron's last run ended `task_sync_done` (or start it with **Run now**).
- `uv run --group deploy python scripts/railway_config.py plan` says the configuration is up to date: nothing was
  changed on the dashboard.

To read a service's logs outside the dashboard, export them as JSON (or `railway logs --service <service> --json`): the
plain-text export keeps only the level and drops structlog's message and fields.

If `control-worker` keeps running the previous version after a deploy (its log shows it starting the old factory
SHA, which `GET /api/v1/version` no longer names as current, and never the new one), restart it (**Restart** on its
latest deployment): it starts again from the API's current version. This is a bug of the supervisor (`fact control`),
not of the configuration (`tasks/backlog.md`, Cloud deploy).

## 12. Connecting a runner

The runner runs its projects' workflows and control activities, in each project's Temporal namespace, and every
workspace activity (clones, checks, agent sessions) on its machine: your PC, or a server such as a VPS. While none of a
project's runners is connected, its tasks wait (no runner connected). It opens outbound connections only: the API over
HTTPS, and Temporal over the TCP proxy. One runner serves any number of pools, the factory's included.

Once, for the factory:

1. Set `TEMPORAL_PUBLIC = True` in `.railway/railway.py` and apply (step 4): `temporal` gets a TCP proxy to port
   `7233`. Point the `temporal` CNAME at its host (step 7), and note its port (the service's **Settings > Networking**
   shows it). Commit the change, so the next plan stays up to date (step 11). It serves TLS and refuses a call without
   a valid JWT (`deploy/temporal/README.md`, which checks it).
2. Give it to the runners: in `fact.production.yaml`, `temporal.public` holds the `address`
   (`temporal.sofact.dev:<the TCP proxy's port>`), the `server_name` (`temporal.sofact.dev`) and the `ca_cert`, the
   whole PEM of fact's CA certificate, `ca.pem`. All three are public; `ca.key` never goes here, nor on any server. Once
   deployed, `GET /api/v1/version` answers them as `temporal`, and every installed runner connects with them. Change
   them there when the proxy's port or the CA changes.

On each machine:

1. Install uv, git and Docker (for `docker` pools; a `local` one needs git LFS instead; on a server, let the runner's user run it: `sudo usermod -aG docker
   <user>`, then sign in again). Run the rest as that user, never as root.
2. Install fact at the SHA the API runs (`factory_sha` in `https://api.sofact.dev/api/v1/version`); it is never
   upgraded by hand, as it follows the API's version:

   ```
   uv tool install "fact-cli @ git+https://github.com/Kahncode/fact@<SHA>#subdirectory=cli"
   ```

3. Join each pool with its token (step 10, or the command Connect a runner shows):

   ```
   fact runner join --api https://api.sofact.dev --pool _factory/docker --token <its token>
   fact runner join --api https://api.sofact.dev --pool fact/docker --token <its token>
   ```

   `join` checks the token and that the machine reaches Temporal, writes the runner home (`~/.local/share/fact` on
   Linux, `~/Library/Application Support/fact` on macOS, `%LOCALAPPDATA%\fact` on Windows), then installs and starts the
   runner's user service. Joining `_factory` while the runner already runs needs `fact runner stop` and `fact runner
   start` after it (#895).
4. Add the secrets its projects' harnesses reference to `.env` in the runner home: `CLAUDE_CODE_OAUTH_TOKEN`
   (`claude setup-token`'s token, what `claude_code()` references) and any other, under the name its `secret("NAME")`
   gives. A version whose harnesses reference a secret the runner lacks is refused on it (a `machine` refusal in the
   Inbox naming the secret); add it and the next config round loads the version.
5. `fact runner status` shows the service and each pool, connected or not.

The pool tokens are its only credentials: it holds no service token and no GitHub App key, and refuses to start while
its `.env` or environment holds `FACT_SERVICE_TOKEN`, `FACT_GITHUB_APP_PRIVATE_KEY` or
`FACT_GITHUB_APP_PRIVATE_KEY_PATH`. Once a token is revoked the API refuses each of its calls (401): make another
(step 10). There is nothing to do on a deploy: within a minute of the API running a new version, the runner starts it
next to the one it runs, and the old one stops once Temporal reports its runs drained (`19-cloud.md`, Upgrades).

A runner from a clone of fact (`uv run fact runner`, the VS Code launch configuration `fact runner (cloud)`) still works,
each version from a pin of the clone. It takes nothing of Temporal from the API: its `.env` names `FACT_API__URL`,
`FACT_TEMPORAL__ADDRESS`, `FACT_TEMPORAL__TLS=true`, `FACT_TEMPORAL__JWT=true`, `FACT_TEMPORAL__CA_CERT` (the path of
`ca.pem`), `FACT_TEMPORAL__SERVER_NAME`, its pools in `FACT_RUNNER__POOLS` (`[{"pool": "_factory/docker", "token_env":
"FACT_POOL_TOKEN_1"}]`), each `FACT_POOL_TOKEN_<n>`, the harnesses' secrets and a `FACT_DATA_DIR` of its own.

Error reports: the runner reports fact's own bugs (an activity exception whose innermost in-app frame is a `fact.*`
module, never a step's typed outcome nor anything of a project's code, commands or agents) to the factory's Sentry,
whose DSN it reads from `GET /api/v1/version`'s `telemetry` every minute (a DSN set or removed on the API reaches it
within a minute). `sentry.report_errors: false` in its
`fact.yaml` (or `FACT_SENTRY__REPORT_ERRORS=false` in its `.env`) turns them off; `fact runner status` says whether
they are on.

A first run: **Run now** on a task of the project (its Tasks tab); its run page shows the steps the runner runs.

## Kill switch

When something goes wrong across the factory (a bad release, a runaway loop, an incident), a factory admin halts it and
can stop every open run (`docs/spec/19-cloud.md`, Kill switch). Both are on Admin's **Kill switch** page
(`https://app.sofact.dev/admin/kill-switch`); when the UI is down, each is one `curl` with the service token, as the
routes are `factory_admin()`, which the service token passes. Set `FACT_SERVICE_TOKEN` (from your password manager) in
the shell for these commands only.

**Halt**: nothing new starts anywhere and no slot is granted (a run asking for one waits); every start is refused, a
person's included. Runs holding a slot go on, and a scheduled task's fire is kept and starts once released. A halt
already set stays as it is.

```
curl -sS -X PUT https://api.sofact.dev/api/v1/admin/halt -H "Authorization: Bearer $FACT_SERVICE_TOKEN" -H "Content-Type: application/json" -d '{"reason": "a bad release"}'
```

**See it**: the halt (since when, by whom, why), or `null` while the factory is not halted.

```
curl -sS https://api.sofact.dev/api/v1/admin/halt -H "Authorization: Bearer $FACT_SERVICE_TOKEN"
```

**Stop all open runs**: each open run is stopped gracefully, as Stop does one (it pushes its work, writes its handoff
note with the reason and holds its task); the answer lists the runs asked (`stopped`) and those Temporal refused
(`failed`). Halt first, or the scheduler starts new runs in their place. A run whose stop does not end within
`upgrade.stop_limit` (10 minutes) can then be terminated from its run page with Stop's "Terminate at once".

```
curl -sS -X POST https://api.sofact.dev/api/v1/admin/runs/stop -H "Authorization: Bearer $FACT_SERVICE_TOKEN" -H "Content-Type: application/json" -d '{"reason": "an incident"}'
```

**Release**: work starts again at once (every pool is filled), the fires kept while halted included. It answers `204`.

```
curl -sS -X DELETE https://api.sofact.dev/api/v1/admin/halt -H "Authorization: Bearer $FACT_SERVICE_TOKEN" -H "Content-Type: application/json" -d '{"reason": "fixed in 0.24.1"}'
```

A person's halt and release are in the audit log; the service token's are not, as the service is never an actor.

## Backup and recovery

The factory database is the record: it is the one store backed up for recovery, and everything else is rebuilt from
it, from GitHub and from the repositories (`docs/spec/19-cloud.md`, Backup and recovery; no point-in-time recovery and
no copy on another provider, `16-decisions.md`).

| Store | Holds | Backup | Losing it |
| --- | --- | --- | --- |
| Factory database (Supabase) | The registry, access roles, pool tokens, pending instructions, planning drafts, the audit log, runs, steps, costs and outputs | Supabase Pro's daily backups, kept 7 days | Up to 24 h: what changed since the backup. Tasks come back from GitHub, PR states from the task sync; notifications and costs since then are lost; a project registered or a pool token created since is redone by hand |
| Temporal's database (`temporal-db`) | Open runs' histories, closed workflows for 14 days, the scheduled tasks' Temporal Schedules, worker deployment versions | Railway's daily backups only, kept about a week; recovery never depends on them | The runs in flight, which restart |
| Artifacts (Supabase Storage) | Logs, transcripts, saved agent sessions, handoff notes | None: Storage is durable | History; a run whose saved session is missing opens a new one, its work being on its task branch |
| The `api` volume | Caches and tools only once the artifact store is S3 | None | Nothing |

Secrets are in Railway and in your password manager (the steps above say where each comes from), and the Railway
project is `.railway/railway.py`.

**Restore the factory database** (lost, or a bad change to undo):

1. Supabase, **Database > Backups**: restore the newest daily backup that predates the problem, into the same
   project (its URL, keys and `FACT_DATABASE_URL` stay as they are). The API's requests fail while it restores.
2. Redeploy `api` (its pre-deploy migrations bring the restored schema up to the deployed version), then
   `control-worker`.

**Bring up an empty Temporal** (`temporal-db` lost or corrupt): redeploy `temporal-db` empty (or restore its own
backup when it is minutes old, after a disk fault), then redeploy `temporal`: `deploy/temporal/start.py` creates the
schemas and registers the `default` namespace itself. Then redeploy `control-worker`, which registers each project's
namespace (`fact-<project>`) again before serving it, and leave the runners on: they register their worker deployment
versions again.

**Then wait one task sync pass**, or click **Run now** on the `sync` cron. The pass reconciles the two databases
(`fact.api.sync.closed_runs`, `lost_runs`, `orphans`), acting only on runs and workflows over 5 minutes old and only
on Temporal's definite *not found*:

- a run open in the database whose workflow Temporal no longer has is recorded `stopped` (reason `lost`, logged
  `run_lost`) and its task started again as a manual start, which resumes its task branch and reuses its PR; a
  planning run keeps its draft instead (it waits in Chats), a closed or dropped task is not started, and a restart
  lost in turn holds its task (`fact:needs-human`) rather than starting again;
- an open workflow no run row holds (the database restored older than Temporal) is terminated (logged
  `workflow_orphan_terminated`), except the factory's own `fire_schedule`.

**What heals by itself:** tasks (the crawl and hydrate read them again from GitHub), PR states (the pull requests
phase), the scheduled tasks' Temporal Schedules (recreated by the pass), worker deployment versions (registered again
by the workers).

**What you redo by hand,** after restoring the factory database: register again each project registered since the
backup (New project), create again each pool token created since (step 10) and give its runners the new token
(`FACT_POOL_TOKEN_1` or `--token`, step 12); a token revoked since the backup is valid again, so revoke it again.

## The demo

`demo.sofact.dev` serves a static, read-only snapshot of the project `fact` (`docs/spec/20-site.md`, The demo): one
Railway service, `demo`, in a Railway environment of its own, also named `demo`, with the snapshot (a *bundle*) on its
volume. It needs no secret, no Supabase, no bucket, no Temporal and no GitHub App, and calls none of them. It is
deployed by hand, code and snapshot together, and is **not** in `.railway/railway.py`, which describes `production`
alone: an apply never touches it, and CI never deploys it.

### 1. Make the snapshot

On the machine the factory runs on, from a checkout of fact (the factory keeps running: the script only reads its
data folder, through a read-only copy of the database, and writes nothing there):

1. Fill `scripts/demo_edits.yaml` (its header documents the format): the runs to leave out, each with its reason
   (only mishaps that say nothing about a real project: fact breaking because fact was changing it, a Claude limit or
   outage), and the runs to stage for a state the moment lacks.
2. Run, with the moment you chose (the first one: 13 Dec 2026, 05:30 UTC) and a new folder outside the data folder:

   ```
   uv run python scripts/demo_snapshot.py --data-dir ~/.fact --project fact --at 2026-12-13T05:30:00Z --edits scripts/demo_edits.yaml --fact-dir .fact --out ../demo-bundle
   ```

   `--env-file` names the factory's `.env`, whose values it scrubs (default: this checkout's `.env`); `--fact-dir`
   the project's `.fact/`, needed when the factory records no checkout for it; `--user` the OS user name to scrub (default:
   yours; this machine's name and Railway TCP proxy addresses are scrubbed too). betterleaks must be installed ahead (`uv run python -I core/src/fact/core/betterleaks.py .tools`, once).
3. Read what it prints: the tables it emptied (every table it does not list, by name), the runs cut, opened again,
   left out and staged, the days removed, and what the scrub found, counted per rule and per place, never a value.
   A file betterleaks finds something in is left out whole and named. If the final scan of the finished bundle finds
   anything, the script deletes the bundle and exits 1: fix the cause (a rule, a planted file) and run it again.

The bundle is a folder: `fact.db`, `artifacts/` (the kept runs' logs, transcripts and changes), `home/.fact/` (the
project's settings and workflows) and `demo.json` (the project and the moment). It is never committed.

### 2. Preview it

Build the UI once (`pnpm build` in `web/`), then serve the bundle exactly as the image does:

```
uv run python -m fact.api.demo --bundle ../demo-bundle --port 8010
```

Open `http://127.0.0.1:8010` (8000 is the running factory's) in a private window: `/` opens the project, the banner reads "Demo: a static snapshot of
fact building fact, edited to show every state. Read only.", relative times and "last 7 days" are those of the moment,
and nothing can be changed. Read the runs, their logs and transcripts, the Inbox and the tasks as a visitor will:
**what is published cannot be recalled.** The server works on a copy, so the bundle stays as it was.

### 3. The Railway environment `demo`

Once, in the Railway project `fact`:

1. **Create the environment empty**: **Environments > New Environment > Empty Environment**, named `demo`. Never
   **Duplicate** `production`: a duplicate copies its variables, its secrets among them. Railway isolates each
   environment's private network, so nothing in `demo` reaches production's Temporal or API.
2. **One service**: in `demo`, **New > GitHub Repo > Kahncode/fact**, named `demo`. Its Dockerfile is
   `docker/demo.Dockerfile`: set it under **Settings > Build** (Dockerfile path) or as the variable
   `RAILWAY_DOCKERFILE_PATH`, the build's setting and the only variable the service has (no secret: the image needs
   none). No branch trigger (leave the branch empty, so a push deploys nothing), healthcheck path `/health`.
3. **A volume**: right-click the service, **Attach volume**, mount path `/bundle` (1 GB is plenty; more if the
   artifacts are larger).
4. **The domain**: under **Settings > Networking**, **Custom Domain** `demo.sofact.dev`, port 8000. In Cloudflare,
   add the `CNAME` record `demo` Railway shows, proxied like `app` (§7), with no Access application: the demo is
   public.

### 4. Upload and deploy

1. `railway link --project fact --environment demo --service demo`.
2. Upload the bundle to the volume with `railway volume files` (replacing what is there: the folder holds one bundle,
   `demo.json` and `fact.db` at the volume's root).
3. Deploy the commit the bundle was made with: `railway redeploy --service demo --commit <sha> --yes` (the snapshot's
   database is migrated on the server's copy at each start, so a newer commit works too, never an older one).
4. Check `https://demo.sofact.dev`: it opens the project signed out, `https://demo.sofact.dev/api/v1/version` names the
   project and the moment under `demo`, and a `POST` answers 405.

A new snapshot replaces the old one the same way (steps 1, 2 and 4); nothing refreshes it on a schedule.
