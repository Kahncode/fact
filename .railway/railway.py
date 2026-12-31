"""
The hosted factory on Railway, as Infrastructure as Code (`docs/guides/deploy.md`, `docs/spec/hosting.md`).

This file is the whole `fact` project: `railway config plan` diffs it against the linked environment and `railway
config apply` makes the environment match it. A resource, volume or variable left out of it is deleted by an apply, so
every secret is declared here with `preserve()` (its value is set in Railway, never in git) and the volumes are named as
Railway named them. Run the CLI through `scripts/railway_config.py`, which gives it this file's SDK (`railway-sdk`, the
`deploy` dependency group).

Services: `api` (the API and the built UI), `foreman` (the always-on service),
`temporal` (Temporal's server with fact's authorizer), `temporal-db` (Railway's Postgres, Temporal's database),
`temporal-ui` (Temporal's Web UI), `cloudflared` (the Cloudflare Tunnel to it) and `deploy-cron` (the hourly deploy's
check). `temporal-ui` has no domain and no
TCP proxy: the only way in is the Tunnel, which Cloudflare Access guards (`temporal-admin.sofact.dev`,
`docs/guides/deploy-accounts.md`, Cloudflare), as Railway's edge would let a request around Access reach a Railway
domain.

This file holds the configuration, never which commit runs: an apply changes configuration and starts no deployment of
its own, and a source's `commitSha` is not one it moves (from 1 to 13 Dec 2026 every version bump's apply left
services pinned to the commit the first one set, and nothing deployed). No source names a branch (but a new service's
until its first apply, `from_repository`), so Railway deploys nothing on a push; CI's `deploy` job deploys a version
bump of `main` by applying this file, then deploying that commit to each service that runs it (`railway redeploy
--commit`, `scripts/railway_deploy.py`; `docs/guides/deploy-railway.md`, `docs/spec/upgrades.md`, Upgrades).
"""

from railway_sdk import define_railway, postgres, preserve, project, service, volume

REPOSITORY = "Kahncode/fact"
REGION = "europe-west4-drams3a"

# Temporal's public frontend (7233, TLS and JWT) gets a TCP proxy only while a runner connects from outside Railway
# (`docs/guides/connect-a-runner.md`): on since the PC's runner joined, as its host is what the `temporal` CNAME names.
# Commit the value applied, or the next plan is not up to date. The internal frontend 7236 never gets one.
TEMPORAL_PUBLIC = True

# The port `temporal-ui` serves on, which the Tunnel's public hostname names (`http://temporal-ui.railway.internal:8080`)
TEMPORAL_UI_PORT = 8080

# The secrets, and the keys of fact's own accounts, set on `api` and nowhere else: the other services reference them
# (`api.env.<NAME>`). Sentry and PostHog stay off while theirs have no value
API_SECRETS = (
    "FACT_DATABASE_URL",
    "FACT_SUPABASE__URL",
    "FACT_SUPABASE__PUBLISHABLE_KEY",
    "FACT_SUPABASE__SECRET_KEY",
    "FACT_EMAIL__RESEND_API_KEY",
    "FACT_SESSION_SECRET",
    "FACT_SERVICE_TOKEN",
    "FACT_GITHUB_APP_ID",
    "FACT_GITHUB_APP_PRIVATE_KEY",
    "FACT_GITHUB_WEBHOOK_SECRET",
    "FACT_TEMPORAL_JWT_KEY",
    "FACT_ARTIFACT_STORE__S3__ENDPOINT_URL",
    "FACT_ARTIFACT_STORE__S3__REGION",
    "FACT_ARTIFACT_STORE__S3__BUCKET",
    "FACT_ARTIFACT_STORE__S3__ACCESS_KEY_ID",
    "FACT_ARTIFACT_STORE__S3__SECRET_ACCESS_KEY",
    "FACT_SENTRY__DSN",
    "SENTRY_AUTH_TOKEN",  # a build argument too: the UI's build uploads its source maps with it
    "FACT_POSTHOG__API_KEY",
)

# The UI's build arguments (`docker/api.Dockerfile`): Vite exposes only `VITE_` variables, so they reference the API's
# values on the same service, set once
UI_BUILD = {
    "VITE_SUPABASE_URL": "${{FACT_SUPABASE__URL}}",
    "VITE_SUPABASE_PUBLISHABLE_KEY": "${{FACT_SUPABASE__PUBLISHABLE_KEY}}",
}

# A service's private host is `<its name>.railway.internal`, Railway's default, which `fact.production.yaml` names
# (`api.railway.internal:8000`, `temporal.railway.internal:7236`): so a service is never renamed, and never given
# another private name (`networking.privateNetworkEndpoint`, which Railway does not report back when it is the default,
# so the plan would never settle).


def from_repository(dockerfile: str, *, first_deploy: bool = False) -> dict:
    """
    Build from `dockerfile` in this repository, at the commit CI's `deploy` job deploys.

    The source names no branch and the build no watch paths, so Railway deploys nothing on a push (#117): CI's
    `deploy` job is the only way a deploy starts (`scripts/railway_deploy.py`).

    `first_deploy` is for a service the project does not have yet: Railway refuses to create a GitHub source with no
    branch, so it names `main` until the apply that creates the service has run, behind Wait for CI and watch paths on
    its Dockerfile so that only a change to its image deploys it. Drop it once the service exists
    (`docs/guides/deploy-railway.md`).
    """
    source: dict = {"type": "github", "repo": REPOSITORY}
    build: dict = {"builder": "DOCKERFILE", "dockerfilePath": dockerfile}
    if first_deploy:
        source |= {"branch": "main", "checkSuites": True}
        build["watchPatterns"] = [dockerfile]
    return {"source": source, "build": build, "replicas": {REGION: 1}}


@define_railway
def main(ctx=None):  # noqa: ANN001, ANN201, ARG001 - the signature railway-sdk calls
    temporal_db = postgres("temporal-db")
    # `api`'s `/data` (the factory's data folder, `fact.production.yaml`), named `temporal-volume` when it was made
    data = volume("temporal-volume", {"region": REGION, "sizeMB": 5000})
    postgres_data = volume("postgres-volume", {"region": REGION, "sizeMB": 5000})

    api = service(
        "api",
        **from_repository("docker/api.Dockerfile"),
        # Migrations run once per deploy, before the new version takes traffic; one that fails stops the deploy
        preDeploy="python -m fact.core.migrate",
        start="python -m fact.api",
        healthcheck="/health",
        healthcheckTimeout=120,
        deploy={"restartPolicyType": "ON_FAILURE", "restartPolicyMaxRetries": 10},
        # `app.` for browsers, `api.` for the webhook, runners and CI (`docs/guides/deploy-accounts.md`, Cloudflare):
        # the same service on both
        domains=[{"domain": "app.sofact.dev", "port": 8000}, {"domain": "api.sofact.dev", "port": 8000}],
        volumeMounts={"/data": data},
        env={
            # The healthcheck's port: Railway picks one itself unless it is set, and the API binds 8000
            "PORT": "8000",
            **{name: preserve() for name in API_SECRETS},
            "FACT_POSTHOG__HOST": "https://eu.i.posthog.com",
            **UI_BUILD,
        },
    )

    # The foreman, from the `api` image: always on, one instance (`replicas`), a pass over each project an hour after its
    # last one started (`foreman.interval_seconds`) and over a new project within seconds. Two instances while a deploy
    # replaces it each hold the projects they pass, in the database, so no project gets two at once
    foreman = service(
        "foreman",
        **from_repository("docker/api.Dockerfile", first_deploy=True),
        start="python -m fact.api.foreman",
        deploy={"restartPolicyType": "ALWAYS"},
        env={
            name: api.env[name]
            for name in (
                "FACT_DATABASE_URL",
                "FACT_SERVICE_TOKEN",
                "FACT_GITHUB_APP_ID",
                "FACT_GITHUB_APP_PRIVATE_KEY",
                "FACT_SENTRY__DSN",
                "FACT_POSTHOG__API_KEY",
                "FACT_POSTHOG__HOST",
            )
        },
    )

    temporal = service(
        "temporal",
        **from_repository("docker/temporal.Dockerfile"),
        deploy={"restartPolicyType": "ALWAYS"},
        tcp=[7233] if TEMPORAL_PUBLIC else [],
        env=temporal_env(temporal_db),
    )

    # Temporal's Web UI on the internal frontend (no TLS, no JWT: the private network is the trust boundary, as for
    # `api`). No domain and no TCP proxy: `cloudflared` is the only way in (`docs/guides/deploy-accounts.md`,
    # Cloudflare)
    temporal_ui = service(
        "temporal-ui",
        **from_repository("docker/temporal-ui.Dockerfile"),
        deploy={"restartPolicyType": "ALWAYS"},
        env={
            "TEMPORAL_ADDRESS": "temporal.railway.internal:7236",
            "TEMPORAL_DEFAULT_NAMESPACE": "default",
            # The Tunnel's public hostname names this port; "::" as Railway's private network is IPv6
            "TEMPORAL_UI_PORT": str(TEMPORAL_UI_PORT),
            "TEMPORAL_UI_IP": "::",
        },
    )

    # The Cloudflare Tunnel to `temporal-ui`: it dials out to Cloudflare, so it needs no domain and no TCP proxy. It
    # fails to start until `TUNNEL_TOKEN` is set (`docs/guides/deploy-accounts.md`, Cloudflare)
    cloudflared = service(
        "cloudflared",
        **from_repository("docker/cloudflared.Dockerfile"),
        deploy={"restartPolicyType": "ALWAYS"},
        env={"TUNNEL_TOKEN": preserve()},
    )

    # The hourly deploy (`docs/guides/deploy-railway.md`): it starts the `Deploy` workflow when `main` has a commit to
    # deploy, then exits until the next hour. Its token starts workflows and no more: it holds no key of Railway's,
    # Supabase's or the GitHub App's
    deploy_cron = service(
        "deploy-cron",
        **from_repository("docker/deploy-cron.Dockerfile", first_deploy=True),
        deploy={"cronSchedule": "23 * * * *", "restartPolicyType": "NEVER"},
        env={"GITHUB_REPOSITORY": REPOSITORY, "GITHUB_TOKEN": preserve()},
    )

    return project(
        "fact",
        resources=[temporal_db, postgres_data, data, api, foreman, temporal, temporal_ui, cloudflared, deploy_cron],
    )


def temporal_env(temporal_db) -> dict:  # noqa: ANN001 - a railway-sdk node
    """Return the `temporal` service's variables (`deploy/temporal/README.md`)."""
    return {
        "DB": "postgres12",
        "POSTGRES_SEEDS": temporal_db.env.PGHOST,
        "DB_PORT": temporal_db.env.PGPORT,
        "POSTGRES_USER": temporal_db.env.PGUSER,
        "POSTGRES_PWD": temporal_db.env.PGPASSWORD,
        "DEFAULT_NAMESPACE": "default",
        "DEFAULT_NAMESPACE_RETENTION": "14d",
        "BIND_ON_IP": "::",
        "TEMPORAL_BROADCAST_ADDRESS": "::1",
        # The frontend's certificate from fact's CA, base64 (`deploy/temporal/README.md`, The certificate)
        "TEMPORAL_TLS_FRONTEND_CERT_DATA": preserve(),
        "TEMPORAL_TLS_FRONTEND_KEY_DATA": preserve(),
        # The JWKS runners' Temporal JWTs are checked against: the API's, over the private network
        "TEMPORAL_JWKS_URL": "http://api.railway.internal:8000/api/v1/temporal/jwks",
        # A project's runners run its workflows and control activities in its namespace (`deploy/temporal/README.md`)
        "TEMPORAL_RUNNER_WORKFLOWS": "true",
    }
