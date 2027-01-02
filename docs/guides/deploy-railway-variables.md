# Deploy: service variables

Every variable the hosted factory's Railway services need, and how to set up Sentry and PostHog. Creating the project is
in [Deploy: Railway](deploy-railway.md).

## Service variables

`.railway/railway.py` declares every variable. A value that is not a secret is written there. A secret is declared with
`preserve()` and its value set in Railway, on `api` only: the other services reference it (`${{api.<NAME>}}`).

**Add an optional variable to the file before you set it.** An apply deletes a variable set in Railway but not declared
in the file, so the next deploy fails on it, as [no merged PR's plan showed that
deletion](deploy-railway.md#changing-the-project). The reverse is harmless: `preserve()` never creates a value, so a
secret the file declares and Railway does not hold yet is left out by the apply, and the API runs without it until it is
set.

Never set `FACT_FACTORY_SHA` on Railway: it would pin every build to one commit. The images take their commit from
`RAILWAY_GIT_COMMIT_SHA`, which Railway passes to every build.

### `temporal-db`

Railway's Postgres sets its own (`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE`): nothing to add. It has no
TCP proxy, so only `temporal` reaches it, on the private network.

### `temporal`

All are in the file; the table is in [`deploy/temporal/README.md`](../../deploy/temporal/README.md). Set only the
frontend's certificate and key, `TEMPORAL_TLS_FRONTEND_CERT_DATA` and `TEMPORAL_TLS_FRONTEND_KEY_DATA`, which that page
says how to make.

Its JWKS is the API's. Until `FACT_TEMPORAL_JWT_KEY` is set on `api` it is empty, and the public frontend accepts no
JWT.

### `api`

Required. "File" means the value is in the file and there is nothing to set.

| Variable | Value |
| --- | --- |
| `PORT` | File: `8000`, the port of Railway's healthcheck. Railway picks one itself otherwise, and the first deploy's healthcheck fails, as the API binds 8000 |
| `FACT_DATABASE_URL` | The Supabase session pooler URI |
| `FACT_SUPABASE__URL` | `https://<ref>.supabase.co`; the JWKS URL and the issuer derive from it |
| `FACT_SUPABASE__PUBLISHABLE_KEY` | The Supabase publishable key |
| `FACT_SESSION_SECRET` | The session secret. With `FACT_SUPABASE__URL` and without it, the API refuses to start |
| `FACT_SERVICE_TOKEN` | The service token |
| `FACT_GITHUB_APP_ID` | The App ID |
| `FACT_GITHUB_APP_PRIVATE_KEY` | The App's private key: the whole PEM, on several lines or on one with `\n` |
| `FACT_GITHUB_WEBHOOK_SECRET` | The webhook secret |
| `FACT_TEMPORAL_JWT_KEY` | The Temporal JWT key: the whole PEM, written the same way |
| `FACT_ARTIFACT_STORE__S3__ENDPOINT_URL` | `https://<ref>.supabase.co/storage/v1/s3` |
| `FACT_ARTIFACT_STORE__S3__REGION` | The project's region, such as `eu-central-1` |
| `FACT_ARTIFACT_STORE__S3__BUCKET` | `artifacts` |
| `FACT_ARTIFACT_STORE__S3__ACCESS_KEY_ID` | The S3 access key id |
| `FACT_ARTIFACT_STORE__S3__SECRET_ACCESS_KEY` | Its secret |
| `VITE_SUPABASE_URL` | File: `${{FACT_SUPABASE__URL}}`, a build argument of the UI |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | File: `${{FACT_SUPABASE__PUBLISHABLE_KEY}}`, a build argument, public |

Where the secrets come from: [Before you start](deploy.md#before-you-start) and [The accounts](deploy-accounts.md).

Optional:

| Variable | Value |
| --- | --- |
| `FACT_TEMPORAL__JWT_LIFETIME` | How long a runner's Temporal JWT is valid; default `PT10M` |
| `FACT_SUPABASE__SECRET_KEY` | A secret: the Supabase secret (or legacy `service_role`) key, with which an invitation creates the account. Without it, or without the next, the factory cannot invite ([Email through Resend](deploy-accounts.md#email-through-resend)) |
| `FACT_EMAIL__RESEND_API_KEY` | A secret: the Resend API key the invitation is sent with |
| `FACT_EMAIL__SENDER` | The invitation's `From`; default `fact <no-reply@sofact.dev>` |
| `FACT_SUPABASE__AUDIENCE` | Default `authenticated` |
| `FACT_GITHUB_RUNNERS__AUDIENCE` | The audience a GitHub runners job's OIDC token must carry; default `fact` |
| `FACT_LOG_LEVEL` | Default `INFO` |
| `FACT_SENTRY__DSN` | The Sentry project's DSN. Without it nothing is sent to Sentry |
| `SENTRY_AUTH_TOKEN` | A secret and a build argument: the UI's build uploads its source maps with it |
| `FACT_POSTHOG__API_KEY` | The PostHog project's key. Without it nothing is sent to PostHog |
| `FACT_POSTHOG__HOST` | `https://eu.i.posthog.com`, written in the file |

The DSN and the PostHog key are public by design: `GET /api/v1/version` answers them, which configures the UI and the
runners.

The API holds no harness secret, not even Claude Code's token. A runner reads them from its own machine ([Connect a
runner](connect-a-runner.md)), and a GitHub runners job from the project's Actions secrets ([GitHub runner
setup](github-runner-setup.md)). Why: [Secrets come from the
runner](../adr/2026-12-03-secrets-come-from-the-runner-fact-stores-none.md).

### The UI's build

A `VITE_` value is baked in when the UI is built: change one, then redeploy. A UI built without the two has no Supabase
sign-in: its login page asks for the one-time link `fact dev` prints, which the hosted API never makes.

### The image's commit

An image has no `.git`, so it records the commit Railway built it from, which `GET /api/v1/version` names. The runners
follow that commit: it is half of every version's build id, so one on another commit would poll queues no run uses.

`factory_sha` reads `unknown` when the build did not get the commit, and the runners then wait.

Railway's checkout leaves out git LFS files, so the `api` image's `lfs` stage fetches the UI's brand images and pencil
masks from GitHub (`deploy/api/lfs_fetch.py`). They are fetched at build, not kept on a volume, because they are part of
the UI's build and versioned with the code. A GitHub LFS outage fails the `api` build.

### `foreman`

All are in the file, as references to `api`'s: `FACT_DATABASE_URL`, `FACT_SERVICE_TOKEN`, `FACT_GITHUB_APP_ID`,
`FACT_GITHUB_APP_PRIVATE_KEY`, `FACT_SENTRY__DSN`, `FACT_POSTHOG__API_KEY` and `FACT_POSTHOG__HOST`.

It is the foreman, always on, one instance, restarted whenever it stops. Each project gets a pass about an hour after
its last one started (`foreman.interval_seconds`), which stops itself after 10 minutes (`foreman.max_seconds`); 3
projects are passed over at once (`foreman.passes_at_once`). A project never gets two passes at once, not even while a
deploy runs the old and the new instance together: a pass holds its project in the database.

### `temporal-ui`

All are in the file:

| Variable | Value |
| --- | --- |
| `TEMPORAL_ADDRESS` | `temporal.railway.internal:7236`, the internal frontend: no TLS and no JWT, the private network is the trust boundary |
| `TEMPORAL_DEFAULT_NAMESPACE` | `default`, where nothing of fact's runs; the UI lists the projects' `fact-<project>` too |
| `TEMPORAL_UI_PORT` | `8080`, the port the Tunnel's public hostname names |
| `TEMPORAL_UI_IP` | `::`, as Railway's private network is IPv6 |

### `cloudflared`

Set `TUNNEL_TOKEN`, the [Tunnel's token](deploy-accounts.md#temporals-ui-behind-access). Until then the service fails to
start.

### `deploy-cron`

`GITHUB_REPOSITORY` is in the file. Set `GITHUB_TOKEN`, a token that can start this repository's workflows and nothing
else:

1. On GitHub, [create a fine-grained token](https://github.com/settings/personal-access-tokens/new) named `fact
   deploy-cron`: **Only select repositories**, `Kahncode/fact`; **Repository permissions > Actions: Read and write**.
2. Give it no expiration, or note the date: once it expires, the hourly deploy stops until it is replaced.
3. Set it as `GITHUB_TOKEN` on `deploy-cron`.

Until then each run fails, naming the missing variable, and nothing is deployed on the hour. Why not the GitHub App's
key: it opens every project's repositories, and [only the API and the foreman hold it](../spec/hosting.md).

## Sentry and PostHog

fact's own bugs go to Sentry and product analytics to PostHog, both in the EU and both off until their keys are set.
What is sent, and what never is, is in [Telemetry](../spec/telemetry.md).

1. **Sentry project.** Create an organization in the EU data region (`de.sentry.io`) and a Python project `fact`. Its
   DSN (**Project Settings > Client Keys**) is `FACT_SENTRY__DSN` on `api`, referenced by `foreman`. The UI and the
   runners read it from `GET /api/v1/version`.
2. **Readable stack traces in the UI.** Create an organization auth token (**Settings > Developer Settings >
   Organization Tokens**), which may upload source maps and create releases. Set it as `SENTRY_AUTH_TOKEN` on `api`. The
   build uploads the source maps and keeps them out of the image. A failed upload only warns in the build log.
3. **Uptime monitor.** In **Alerts > Uptime Monitors > Add**: URL `https://api.sofact.dev/health/factory`, method `GET`,
   interval 1 minute, environment `production`. It answers 503 when the database, Temporal or the task sync is down, and
   its body names which ([The factory's health](../as-built/observability.md#the-factorys-health)). Sentry retries a
   failure before it calls it down.
4. **Alerts.** The uptime monitor is the only thing that alerts. In **Alerts > Create Alert**, for that monitor, notify
   the factory's admins by email when it goes down and when it recovers. Remove the issue alert rule Sentry creates with
   a new project, so a new error emails no one.
5. **PostHog project.** Create one in the EU cloud. Its project API key is `FACT_POSTHOG__API_KEY` on `api`, referenced
   by `foreman`.
6. **PostHog settings.** Turn on **Cookieless server hash mode**: a signed-out viewer of a public project is counted
   without cookies, and PostHog drops such events otherwise. Leave autocapture, heatmaps, session replay and surveys
   off.
7. **Set the values** of `FACT_SENTRY__DSN`, `SENTRY_AUTH_TOKEN` and `FACT_POSTHOG__API_KEY` on `api` in Railway, then
   deploy the change. `.railway/railway.py` already declares them.

`sentry.environment` (`production`) and `sentry.traces_sample_rate` (`0.1`, the share of requests and of the foreman's
project passes traced) are in `fact.production.yaml`. `FACT_SENTRY__ENVIRONMENT` and `FACT_SENTRY__TRACES_SAMPLE_RATE`
override them.
