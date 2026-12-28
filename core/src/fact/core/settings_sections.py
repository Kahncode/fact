"""
The sections of the factory settings (`fact.core.settings.Settings`), and a registered project's reference.

The sections: Temporal, the UI, the API, the task sync, the foreman, access, the interactive sessions, Claude, Codex, the
worker, upgrades, GitHub runners, Supabase, the artifact store, and the error reports and analytics (Sentry, PostHog).
"""

from datetime import timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PublicTemporalSettings(_Section):
    """
    Temporal's public frontend, as runners on other machines reach it: over TLS, with a Temporal JWT.

    Nothing here is secret: the API gives it to anyone (`GET /api/v1/version`), and an installed runner takes it from
    there (`fact.cli.public_temporal`).
    """

    address: str = Field(pattern=r"^.+:\d+$")  # host:port
    server_name: str | None = None  # the name its certificate is checked against; None: the address's host
    ca_cert: str | None = None  # the PEM of the CA its certificate is signed by; None: the system's roots


class TemporalSettings(_Section):
    address: str = "localhost:7233"
    namespace: str = "default"
    # Temporal's Web UI, for the run page's Open in Temporal (factory admins only); None: no link. Each environment sets
    # it (`fact.yaml`: the one `fact dev` starts), the hosted factory none until one is hosted
    ui_url: str | None = None
    retention_days: int = Field(default=30, ge=1)  # `fact dev` sets it on the namespace: closed histories go after it
    # A runner on another machine reaches the public frontend (`docs/spec/connecting-a-runner.md`, How a runner
    # connects): over TLS, trusting only `ca_cert` (fact's own CA; None: the system's roots), checked against
    # `server_name` (None: the address's host), with a Temporal JWT it asks the API for (`jwt`) and refreshes before it
    # expires
    tls: bool = False
    ca_cert: Path | None = None
    server_name: str | None = None
    jwt: bool = False
    # What the API tells installed runners to connect to, the API's setting; None: what each runner's own settings say
    public: PublicTemporalSettings | None = None
    # how long a Temporal JWT the API issues is valid (the API's setting)
    jwt_lifetime: timedelta = Field(default=timedelta(minutes=10), gt=timedelta(0))


class UiSettings(_Section):
    # The UI's public origin, which every run link fact writes outside itself points to (`<url>/projects/<project>/runs/
    # <run id>`: the PR footer, the task's comments, notifications); None: no link. Each environment sets it
    url: str | None = None


class ApiSettings(_Section):
    host: str = "127.0.0.1"
    port: int = 8000
    # The URL clients reach the API at when it is not `http://<host>:<port>` (hosted: the foreman's private
    # `http://api.railway.internal:8000`, a runner's `https://api.sofact.dev`); None: derived from host and port
    url: str | None = None
    # `/stream` connections of anonymous visitors (public projects) open at once in this process; one more is 429
    anonymous_stream_limit: int = Field(default=100, ge=0)


class ConcurrencySettings(_Section):
    max_failed_runs: int = Field(default=3, ge=1)  # the scheduler stops restarting a task after this many failed runs


class TaskSyncSettings(_Section):
    """The task sync (`fact.api.sync`): the retries of a first sync, and the rate floor of its reading."""

    # a first sync that failed (or met the rate floor) is tried again after this, doubled at each failure, at most max
    first_sync_retry_seconds: float = Field(default=30.0, gt=0)
    first_sync_retry_max_seconds: float = Field(default=1800.0, gt=0)
    rate_floor: int = Field(default=500, ge=0)  # an installation with fewer requests left is skipped until its reset


class ForemanSettings(_Section):
    """The foreman (`python -m fact.api.foreman`), the always-on service: when each project gets its pass, and how long."""

    interval_seconds: float = Field(default=3600.0, gt=0)  # a project is due this long after its last pass started
    interval_jitter: float = Field(default=0.08, ge=0, lt=1)  # give or take up to this share of it, at random
    max_seconds: float = Field(default=600.0, gt=0)  # a pass's time box; what it did not reach is due at once
    dev_interval_seconds: float = Field(default=600.0, gt=0)  # under `fact dev`, a project is due this often
    dev_max_seconds: float = Field(default=60.0, gt=0)  # and its pass gets this time box
    passes_at_once: int = Field(default=3, ge=1)  # projects passed at the same time; those going live have as many more
    look_seconds: float = Field(default=5.0, gt=0)  # how often the foreman looks for what is due


class AccessSettings(_Section):
    """People's roles on projects, read from GitHub into `project_access` (`fact.api.project_access`)."""

    ttl: timedelta = Field(default=timedelta(minutes=15), gt=timedelta(0))  # a row older than this is read again
    # a `member` or `admin` row not refreshed for this long stops counting (fail closed); a `viewer` row keeps counting
    max_age: timedelta = Field(default=timedelta(hours=6), gt=timedelta(0))


class InteractiveSettings(_Section):
    """Interactive sessions, such as a planning run's (`docs/spec/planning-sessions.md`, The planner)."""

    # a planning session's run ends `stopped` this long after its last reply without a message, keeping its draft
    # (YAML: seconds or ISO 8601)
    idle_stop: timedelta = Field(default=timedelta(minutes=30), gt=timedelta(0))


class ClaudeReserve(_Section):
    """The share of each usage window of a Claude subscription a runner leaves to the person (0..1)."""

    five_hour: float = Field(default=0.10, ge=0, le=1)
    weekly: float = Field(default=0.05, ge=0, le=1)  # each of the `seven_day*` windows


class CodexReserve(_Section):
    """The share of each usage window of a ChatGPT subscription a runner leaves to the person (0..1)."""

    five_hour: float = Field(default=0.10, ge=0, le=1)
    weekly: float = Field(default=0.05, ge=0, le=1)
    monthly: float = Field(default=0.05, ge=0, le=1)  # the 30-day window, a free plan's only one


class ClaudeSettings(_Section):
    # a runner pauses the pools it serves once a window of its account reaches `1 - reserve` (`fact.core.usage_reserve`)
    reserve: ClaudeReserve = Field(default_factory=ClaudeReserve)
    # where the runner learns its account's windows: `stream`, from its agent steps alone; `login`, also from the usage
    # endpoint read with this machine's own Claude Code login (at most every 5 minutes), the same account as the agents'
    usage_source: Literal["stream", "login"] = "stream"


class CodexSettings(_Section):
    reserve: CodexReserve = Field(default_factory=CodexReserve)  # held as Claude's is, over the Codex account's windows


class WorkerSettings(_Section):
    keep_awake: bool = True  # Windows: keep the machine awake while a run is queued, running or waiting
    # how often the worker asks each project's home for a new `.fact/` version, and stops drained versions' workers
    config_poll_seconds: float = 30.0
    # with GitHub webhooks on (the API records each `push` to a home or base), how often the round still asks each home
    # and base with `git ls-remote`, the fallback of a lost delivery (`fact.worker.config_heads`)
    config_fallback_seconds: float = 300.0


class UpgradeSettings(_Section):
    """How `fact runner` follows the API's version (`docs/spec/upgrades.md`, Upgrades)."""

    # the factory repository versions are fetched from, where the follower has no git checkout (an installed
    # runner); one with a checkout fetches from its `origin`
    repository: str = "https://github.com/Kahncode/fact.git"
    poll_seconds: float = Field(default=60.0, gt=0)  # how often the follower reads `GET /api/v1/version`
    # the restarts after an upgrade (`fact.api.upgrade_restarts`, asked for by the project's runner): a run still open on a version this long after it
    # stopped being current is stopped and its task started again on the current one
    drain_limit: timedelta = Field(default=timedelta(hours=24), gt=timedelta(0))
    # a run asked to stop by the upgrade and not `stopped` this long after is terminated, and its task started again
    stop_limit: timedelta = Field(default=timedelta(minutes=10), gt=timedelta(0))
    # the GitHub environment of the deploy jobs of `repository`'s `main`: only their OIDC token prepares, reads and
    # withdraws a breaking upgrade (`fact.api.breaking_upgrade`, `docs/spec/access.md`)
    deploy_environment: str = "production"


class GitHubRunnersSettings(_Section):
    """The GitHub runners pool (`docs/spec/github-runners.md`, GitHub runners): what the API checks."""

    # the `aud` a job's GitHub OIDC token must carry: the job asks GitHub for a token with it
    audience: str = "fact"


class SupabaseSettings(_Section):
    """Supabase Auth, the hosted UI's sign-in (`deploy.md`); None: no Supabase sessions (local dev needs none)."""

    url: str | None = None  # the project URL, `https://<ref>.supabase.co`: its JWKS and the JWTs' issuer derive from it
    audience: str = "authenticated"  # the `aud` of a signed-in user's JWT
    # The project's publishable (or legacy `anon`) key, public: sent as `apikey` when the session exchange reads the
    # account's GitHub identity from `<url>/auth/v1/user` (Supabase's gateway refuses a call without it)
    publishable_key: str | None = None
    # The project's secret (or legacy `service_role`) key: inviting creates an account with Supabase's admin API
    # (`fact.api.invitations`); `FACT_SUPABASE__SECRET_KEY` in `.env`. None: the factory cannot invite
    secret_key: SecretStr | None = None


class EmailSettings(_Section):
    """The email fact sends itself (an invitation), through Resend's API; no API key: fact sends none."""

    resend_api_key: SecretStr | None = None  # `FACT_EMAIL__RESEND_API_KEY` in `.env`
    sender: str = "fact <no-reply@sofact.dev>"  # the `From`, on a domain Resend verified


class S3Settings(_Section):
    """Supabase Storage's S3 API (`docs/guides/deploy.md`); only the API reads it, runners get presigned URLs."""

    endpoint_url: str  # Supabase: `https://<ref>.supabase.co/storage/v1/s3`
    region: str = "us-east-1"  # Supabase: the project's region
    bucket: str = "artifacts"
    access_key_id: str
    secret_access_key: SecretStr  # `FACT_ARTIFACT_STORE__S3__SECRET_ACCESS_KEY` in `.env`


class ArtifactStoreSettings(_Section):
    """Where logs and transcripts are kept: the local folder `<data_dir>/artifacts`, or S3 when `s3` is set."""

    s3: S3Settings | None = None
    presign_seconds: int = Field(default=900, gt=0)  # how long a presigned upload or download URL is valid


class SentrySettings(_Section):
    """fact's own errors to Sentry (`docs/spec/telemetry.md`, Errors, monitors and alerts); no DSN: none sent."""

    dsn: str | None = None  # the Sentry project's DSN, public by design; None: no process initialises Sentry
    environment: str | None = None  # the events' environment (hosted: `production`); None: the factory's `env`
    traces_sample_rate: float = Field(default=0.0, ge=0, le=1)  # share of requests, activities and sync passes traced
    # runner-local, in the runner home's `fact.yaml`: false keeps this runner from reporting to the factory's Sentry
    report_errors: bool = True


class PostHogSettings(_Section):
    """Product analytics (`docs/spec/telemetry.md`, Product analytics); no key: nothing captured."""

    api_key: str | None = None  # the PostHog project's key, public by design
    host: str | None = None  # the PostHog host, such as `https://eu.i.posthog.com`


class ProjectRef(_Section):
    """A registered project: a row of the project registry (`fact.api.projects`), or a deprecated `fact.yaml` entry."""

    name: str
    home: str  # GitHub "owner/repo" holding the project's .fact/ folder
    path: Path | None = None  # optional local checkout
