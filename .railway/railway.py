"""
The hosted factory on Railway, as Infrastructure as Code (`docs/deploy.md`, `docs/spec/19-cloud.md`).

This file is the whole `fact` project: `railway config plan` diffs it against the linked environment and `railway
config apply` makes the environment match it. A resource, volume or variable left out of it is deleted by an apply, so
every secret is declared here with `preserve()` (its value is set in Railway, never in git) and the volumes are named as
Railway named them. Run the CLI through `scripts/railway_config.py`, which gives it this file's SDK (`railway-sdk`, the
`deploy` dependency group).

Services: `api` (the API and the built UI), `control-worker` (`fact control`), `sync` (the hourly task sync cron),
`temporal` (Temporal's server with fact's authorizer) and `temporal-db` (Railway's Postgres, Temporal's database).
There is no `temporal-ui` until a Cloudflare Tunnel can guard it (`docs/deploy.md`, Not built yet).

No service deploys on a push: CI deploys a version bump of `main` by applying this file with `FACT_DEPLOY_SHA` set to
the pushed commit, which `api` and `sync` build (`docs/deploy.md` §4, `docs/spec/19-cloud.md`, Upgrades).
"""

import os

from railway_sdk import define_railway, postgres, preserve, project, service, volume

REPOSITORY = "Kahncode/fact"
REGION = "europe-west4-drams3a"

# Temporal's public frontend (7233, TLS and JWT) gets a TCP proxy only while a runner connects from outside Railway
# (`docs/deploy.md`, step 12): on since the PC's runner joined, as its host is what the `temporal` CNAME names. Commit
# the value applied, or the next plan is not up to date. The internal frontend 7236 never gets one.
TEMPORAL_PUBLIC = True

# The secrets set on `api` and nowhere else: the other services reference them (`api.env.<NAME>`)
API_SECRETS = (
    "FACT_DATABASE_URL",
    "FACT_SUPABASE__URL",
    "FACT_SUPABASE__API_KEY",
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
    "VITE_SUPABASE_URL",
    "VITE_SUPABASE_PUBLISHABLE_KEY",
)

# The commit CI deploys (`.github/workflows/ci.yaml`, `deploy`): the pushed commit of a version bump, which Railway
# builds and passes as `RAILWAY_GIT_COMMIT_SHA`. A plan outside that job runs with the commit the API runs now
# (`scripts/railway_config.py`, the `railway-plan` workflow), so it stays up to date and never deploys.
DEPLOY_SHA = os.environ.get("FACT_DEPLOY_SHA") or None


# A service's private host is `<its name>.railway.internal`, Railway's default, which `fact.production.yaml` names
# (`api.railway.internal:8000`, `temporal.railway.internal:7236`): so a service is never renamed, and never given
# another private name (`networking.privateNetworkEndpoint`, which Railway does not report back when it is the default,
# so the plan would never settle).


def from_repository(dockerfile: str, *, commit: str | None = None) -> dict:
    """
    Build from `dockerfile` in this repository, at `commit` when given.

    The source names no branch, so Railway deploys nothing on a push (#117): CI's `deploy` job is the only way a
    deploy starts, by applying this file with `commit` set. A service given no commit (`control-worker`, `temporal`)
    keeps the one it was last deployed from.
    """
    return {
        "source": {"type": "github", "repo": REPOSITORY, "commitSha": commit},
        "build": {"builder": "DOCKERFILE", "dockerfilePath": dockerfile},
        "replicas": {REGION: 1},
    }


@define_railway
def main(ctx=None):  # noqa: ANN001, ANN201, ARG001 - the signature railway-sdk calls
    temporal_db = postgres("temporal-db")
    # `api`'s `/data` (the factory's data folder, `fact.production.yaml`), named `temporal-volume` when it was made
    data = volume("temporal-volume", {"region": REGION, "sizeMB": 5000})
    postgres_data = volume("postgres-volume", {"region": REGION, "sizeMB": 5000})

    api = service(
        "api",
        **from_repository("docker/api.Dockerfile", commit=DEPLOY_SHA),
        # Migrations run once per deploy, before the new version takes traffic; one that fails stops the deploy
        preDeploy="python -m fact.core.migrate",
        start="python -m fact.api",
        healthcheck="/health",
        healthcheckTimeout=120,
        deploy={"restartPolicyType": "ON_FAILURE", "restartPolicyMaxRetries": 10},
        # `app.` for browsers, `api.` for the webhook, runners and CI (`docs/deploy.md` §7): the same service on both
        domains=[{"domain": "app.sofact.dev", "port": 8000}, {"domain": "api.sofact.dev", "port": 8000}],
        volumeMounts={"/data": data},
        env={
            # The healthcheck's port: Railway picks one itself unless it is set, and the API binds 8000
            "PORT": "8000",
            **{name: preserve() for name in API_SECRETS},
        },
    )

    control_worker = service(
        "control-worker",
        **from_repository("docker/control-worker.Dockerfile"),
        start="fact control",
        deploy={"restartPolicyType": "ALWAYS"},
        env={
            name: api.env[name] for name in ("FACT_SERVICE_TOKEN", "FACT_GITHUB_APP_ID", "FACT_GITHUB_APP_PRIVATE_KEY")
        },
    )

    # One task sync pass every hour, from the `api` image; it stops itself after 55 minutes (`task_sync.max_seconds`)
    sync = service(
        "sync",
        **from_repository("docker/api.Dockerfile", commit=DEPLOY_SHA),
        start="python -m fact.api.sync",
        deploy={"cronSchedule": "0 * * * *", "restartPolicyType": "NEVER"},
        env={
            name: api.env[name]
            for name in ("FACT_DATABASE_URL", "FACT_SERVICE_TOKEN", "FACT_GITHUB_APP_ID", "FACT_GITHUB_APP_PRIVATE_KEY")
        },
    )

    temporal = service(
        "temporal",
        **from_repository("docker/temporal.Dockerfile"),
        deploy={"restartPolicyType": "ALWAYS"},
        tcp=[7233] if TEMPORAL_PUBLIC else [],
        env=temporal_env(temporal_db),
    )

    return project("fact", resources=[temporal_db, postgres_data, data, api, control_worker, sync, temporal])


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
