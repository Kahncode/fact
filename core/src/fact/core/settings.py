"""
Factory settings, lowest to highest priority: defaults, fact.yaml, fact.<env>.yaml, .env, FACT_* variables.

The factory's own runner pool is a factory setting (`pools`, `factory.runner_pool`) and serves only the factory
project; every other pool is its project's, declared in its `.fact/project.yaml` (`fact.core.pools`). How a project's
tasks run (default harness and model, step limits, its pools) is project config, `fact.core.project_config`, and each
workflow's settings are its `.fact/workflows/<name>.yaml`, `fact.core.workflow_config`. Which pools a runner on this
machine serves, with each one's token and slots, is `runner.pools`.

As everywhere in pydantic-settings, a real environment variable wins over the same key in `.env`.
"""

import os
import re
from datetime import timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from dotenv import dotenv_values
from fact.core.pools import DEFAULT_POOL, RunnerPoolSettings, check_pools
from fact.core.runner_home import pool_env_file, runner_home
from fact.core.runner_settings import RunnerSettings
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

ENV_PREFIX = "FACT_"
CONFIG_VAR = "FACT_CONFIG"
ENV_VAR = "FACT_ENV"

# core/src/fact/core/settings.py -> repository root
REPO_ROOT = Path(__file__).resolve().parents[4]


class AppEnv(StrEnum):
    LOCAL = "local"
    TEST = "test"
    DEV = "dev"
    PRODUCTION = "production"  # the hosted factory (`fact.production.yaml`, `docs/deploy.md`)


LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TemporalSettings(_Section):
    address: str = "localhost:7233"
    namespace: str = "default"
    ui_url: str = "http://localhost:8233"  # Temporal Web UI, for run links
    retention_days: int = Field(default=30, ge=1)  # `fact dev` sets it on the namespace: closed histories go after it
    # A runner on another machine reaches the public frontend (`docs/spec/19-cloud.md`, How a runner connects): over
    # TLS, trusting only `ca_cert` (fact's own CA; None: the system's roots), checked against `server_name` (None: the
    # address's host), with a Temporal JWT it asks the API for (`jwt`) and refreshes before it expires
    tls: bool = False
    ca_cert: Path | None = None
    server_name: str | None = None
    jwt: bool = False
    # how long a Temporal JWT the API issues is valid (the API's setting)
    jwt_lifetime: timedelta = Field(default=timedelta(minutes=10), gt=timedelta(0))


class ApiSettings(_Section):
    host: str = "127.0.0.1"
    port: int = 8000
    # The URL clients reach the API at when it is not `http://<host>:<port>` (hosted: the control worker's private
    # `http://api.railway.internal:8000`, a runner's `https://api.sofact.dev`); None: derived from host and port
    url: str | None = None
    # `/stream` connections of anonymous visitors (public projects) open at once in this process; one more is 429
    anonymous_stream_limit: int = Field(default=100, ge=0)


class ConcurrencySettings(_Section):
    max_failed_runs: int = Field(default=3, ge=1)  # the scheduler stops restarting a task after this many failed runs


class TaskSyncSettings(_Section):
    """The task sync job (`python -m fact.api.sync`): its time box, the rate floor and how often `fact dev` starts it."""

    max_seconds: float = Field(default=3300.0, gt=0)  # a pass stops after this (hosted: an hourly cron, 55 minutes)
    dev_interval_seconds: float = Field(default=120.0, gt=0)  # `fact dev` starts a pass this often
    dev_max_seconds: float = Field(default=60.0, gt=0)  # and gives it this time box
    rate_floor: int = Field(default=500, ge=0)  # an installation with fewer requests left is skipped until its reset
    hydrate_max_age_seconds: float = Field(default=600.0, ge=0)  # rows re-read in the hydrate phase past this age
    crawl_interval_seconds: float = Field(default=86400.0, ge=0)  # a task repository is listed whole this often
    crawl_pages_per_pass: int = Field(default=5, ge=0)  # pages of 100 issues a pass's crawl reads at most; 0: no crawl


class AccessSettings(_Section):
    """People's roles on projects, read from GitHub into `project_access` (`fact.api.project_access`)."""

    ttl: timedelta = Field(default=timedelta(minutes=15), gt=timedelta(0))  # a row older than this is read again
    # a `member` or `admin` row not refreshed for this long stops counting (fail closed); a `viewer` row keeps counting
    max_age: timedelta = Field(default=timedelta(hours=6), gt=timedelta(0))


class InteractiveSettings(_Section):
    """Interactive sessions, such as a planning run's (`docs/spec/08-planning.md`, The planner)."""

    # a planning session's run ends `stopped` this long after its last reply without a message, keeping its draft
    # (YAML: seconds or ISO 8601)
    idle_stop: timedelta = Field(default=timedelta(minutes=30), gt=timedelta(0))


class ClaudeReserve(_Section):  # share of each Claude usage window a runner leaves to the person (0..1)
    five_hour: float = Field(default=0.10, ge=0, le=1)
    weekly: float = Field(default=0.05, ge=0, le=1)  # `seven_day`, `seven_day_opus` and `seven_day_sonnet`


class ClaudeSettings(_Section):
    # a runner pauses the pools it serves once a window of its account reaches `1 - reserve` (`fact.core.usage_reserve`)
    reserve: ClaudeReserve = Field(default_factory=ClaudeReserve)
    # where the runner learns its account's windows: `stream`, from its agent steps alone; `login`, also from the usage
    # endpoint read with this machine's own Claude Code login (at most every 5 minutes), the same account as the agents'
    usage_source: Literal["stream", "login"] = "stream"


class WorkerSettings(_Section):
    keep_awake: bool = True  # Windows: keep the machine awake while a run is queued, running or waiting
    # how often the worker asks each project's home for a new `.fact/` version, and stops drained versions' workers
    config_poll_seconds: float = 30.0


class FactorySettings(_Section):
    """The factory project's own settings (`fact.core.factory_project`): it has no `project.yaml` a person edits."""

    runner_pool: str = DEFAULT_POOL  # the pool of `pools` its runs execute on (checked by `Settings`)


class UpgradeSettings(_Section):
    """How `fact runner` and `fact control` follow the API's version (`docs/spec/19-cloud.md`, Upgrades)."""

    # the factory repository versions are fetched from, where the follower has no git checkout (the control worker's
    # image); a runner fetches from its own checkout's `origin`
    repository: str = "https://github.com/Kahncode/fact.git"
    poll_seconds: float = Field(default=60.0, gt=0)  # how often the follower reads `GET /api/v1/version`
    # the control worker's cloud upgrade (`fact.cli.cloud_upgrade`): a run still open on a version this long after it
    # stopped being current is stopped and its task started again on the current one
    drain_limit: timedelta = Field(default=timedelta(hours=2), gt=timedelta(0))
    # a run asked to stop by the upgrade and not `stopped` this long after is terminated, and its task started again
    stop_limit: timedelta = Field(default=timedelta(minutes=10), gt=timedelta(0))


class GitHubRunnersSettings(_Section):
    """The GitHub runners pool (`docs/spec/09-runners-and-harnesses.md`, GitHub runners): what the API checks."""

    # the `aud` a job's GitHub OIDC token must carry: the job asks GitHub for a token with it
    audience: str = "fact"


class SupabaseSettings(_Section):
    """Supabase Auth, the hosted UI's sign-in (`docs/deploy.md`); None: no Supabase sessions (local dev needs none)."""

    url: str | None = None  # the project URL, `https://<ref>.supabase.co`: its JWKS and the JWTs' issuer derive from it
    audience: str = "authenticated"  # the `aud` of a signed-in user's JWT
    # The project's publishable (or legacy `anon`) key, public: sent as `apikey` when the session exchange reads the
    # account's GitHub identity from `<url>/auth/v1/user` (Supabase's gateway refuses a call without it)
    api_key: str | None = None


class S3Settings(_Section):
    """Supabase Storage's S3 API (`docs/deploy.md`); only the API reads it, runners get presigned URLs."""

    endpoint_url: str  # Supabase: `https://<ref>.supabase.co/storage/v1/s3`
    region: str = "us-east-1"  # Supabase: the project's region
    bucket: str = "artifacts"
    access_key_id: str
    secret_access_key: SecretStr  # `FACT_ARTIFACT_STORE__S3__SECRET_ACCESS_KEY` in `.env`


class ArtifactStoreSettings(_Section):
    """Where logs and transcripts are kept: the local folder `<data_dir>/artifacts`, or S3 when `s3` is set."""

    s3: S3Settings | None = None
    presign_seconds: int = Field(default=900, gt=0)  # how long a presigned upload or download URL is valid


class ProjectRef(_Section):
    """A registered project: a row of the project registry (`fact.api.projects`), or a deprecated `fact.yaml` entry."""

    name: str
    home: str  # GitHub "owner/repo" holding the project's .fact/ folder
    path: Path | None = None  # optional local checkout


def runs_from_checkout() -> bool:
    """Whether fact runs from a checkout (its `fact.yaml` at the repository root), not installed packages."""
    return (REPO_ROOT / "fact.yaml").is_file()


def config_file() -> Path:
    """
    Path of fact.yaml: `FACT_CONFIG` if set, else the one at the repository root.

    Installed (no checkout, `fact-cli` installed with uv): the runner home's (`fact.core.runner_home`).
    """
    override = os.environ.get(CONFIG_VAR)
    if override:
        return Path(override).expanduser()
    return REPO_ROOT / "fact.yaml" if runs_from_checkout() else runner_home() / "fact.yaml"


def reads_runner_home() -> bool:
    """Whether the settings are the runner home's `fact.yaml` (`fact runner join`), which the runner reads again."""
    return config_file().resolve().parent == runner_home().resolve()


def _default_data_dir() -> Path:
    """`~/.fact` from a checkout; installed, the runner home, which holds the versions too."""
    return Path("~/.fact") if runs_from_checkout() else runner_home()


def project_path(ref: ProjectRef) -> Path | None:
    """Return the checkout path of a project; a relative path is relative to the folder of fact.yaml."""
    if ref.path is None:
        return None
    path = ref.path.expanduser()
    return path if path.is_absolute() else (config_file().resolve().parent / path).resolve()


def _dotenv_path() -> Path:
    return config_file().parent / ".env"


def dotenv_values_here() -> dict[str, str]:
    """Return the variables the settings' `.env` sets (beside `fact.yaml`), those without a value left out."""
    return {k: v for k, v in dotenv_values(_dotenv_path()).items() if v is not None}


def pool_dotenv_values(pool: str) -> dict[str, str]:
    """Return the variables `pools/<project>.<pool>.env` beside `fact.yaml` sets for that pool alone (none: no file)."""
    path = pool_env_file(config_file().parent, pool)
    return {k: v for k, v in dotenv_values(path).items() if v is not None} if path.is_file() else {}


_VAR_PATTERN = re.compile(r"\$\{([^}]+)\}")


def expand_env_vars(obj: Any) -> Any:  # noqa: ANN401
    """
    Replace `${NAME}` in every string of a loaded YAML tree.

    The value comes from the environment variable NAME, else from the contents of the file at path NAME
    (a mounted secret). An unresolvable reference is left as written.
    """
    if isinstance(obj, dict):
        return {k: expand_env_vars(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [expand_env_vars(v) for v in obj]
    if isinstance(obj, str):

        def replace(m: re.Match[str]) -> str:
            name = m.group(1)
            if value := os.environ.get(name):
                return value
            path = Path(name)
            if path.is_file():
                return path.read_text(encoding="utf-8").strip()
            return m.group(0)

        return _VAR_PATTERN.sub(replace, obj)
    return obj


class _ExpandingYamlSource(YamlConfigSettingsSource):
    def _read_file(self, file_path: Path) -> dict[str, Any]:
        return expand_env_vars(super()._read_file(file_path))


def _resolve_env() -> str:
    """FACT_ENV from the environment, else from .env, else `local`; needed to pick the overlay file."""
    value = os.environ.get(ENV_VAR) or dotenv_values(_dotenv_path()).get(ENV_VAR)
    return value or AppEnv.LOCAL.value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        env_nested_delimiter="__",
        extra="ignore",  # .env also carries secrets that later tasks add as fields
        frozen=True,
    )

    env: AppEnv = AppEnv.LOCAL
    log_level: LogLevel | None = None  # None: DEBUG in local and dev, INFO elsewhere
    log_gcp: bool = False  # JSON logs shaped for Google Cloud Logging
    data_dir: Path = Field(default_factory=_default_data_dir)
    # The factory DB on Postgres (`postgresql+asyncpg://...`, hosted: Supabase's pooler in session mode); None: SQLite
    # at `db_path`. A secret (it carries the password), so it belongs in `.env` as `FACT_DATABASE_URL`.
    database_url: SecretStr | None = None
    commit_author_name: str = "fact"
    commit_author_email: str = "fact"
    github_app_id: str | None = None  # App ID or Client ID; both are accepted as the JWT issuer
    github_app_private_key_path: Path | None = None  # PEM file, kept outside any repository
    # The PEM itself, where no file can be mounted (a Railway variable, `FACT_GITHUB_APP_PRIVATE_KEY`); wins over the path
    github_app_private_key: SecretStr | None = None
    github_api_url: str = "https://api.github.com"
    # Hosted: the App's webhook is on (`POST /api/v1/github/webhook`): deliveries refresh the task mirror and wake
    # waiting runs, so a run's polls slow to a fallback (`19-cloud.md`, Webhooks). Off: every wait polls as before.
    github_webhooks: bool = False
    # The App's webhook secret, which signs each delivery (`X-Hub-Signature-256`); `FACT_GITHUB_WEBHOOK_SECRET` in `.env`
    github_webhook_secret: SecretStr | None = None
    # Signs the UI's session cookie outside dev (locally the local token does); a secret, `FACT_SESSION_SECRET` in `.env`
    session_secret: SecretStr | None = None
    # The `service` credential of internal callers outside dev (the control worker, the task sync): the API accepts it
    # and every client sends it (`fact.core.local_auth.auth_headers`); `FACT_SERVICE_TOKEN`. Locally the local token is it
    service_token: SecretStr | None = None
    # The RSA key (PEM) the API signs runners' Temporal JWTs with and publishes the public half of
    # (`GET /api/v1/temporal/jwks`); a secret, `FACT_TEMPORAL_JWT_KEY`. None: the API issues none
    temporal_jwt_key: SecretStr | None = None
    supabase: SupabaseSettings = Field(default_factory=SupabaseSettings)
    github_runners: GitHubRunnersSettings = Field(default_factory=GitHubRunnersSettings)
    temporal: TemporalSettings = Field(default_factory=TemporalSettings)
    api: ApiSettings = Field(default_factory=ApiSettings)
    concurrency: ConcurrencySettings = Field(default_factory=ConcurrencySettings)
    claude: ClaudeSettings = Field(default_factory=ClaudeSettings)
    task_sync: TaskSyncSettings = Field(default_factory=TaskSyncSettings)
    interactive: InteractiveSettings = Field(default_factory=InteractiveSettings)
    access: AccessSettings = Field(default_factory=AccessSettings)
    worker: WorkerSettings = Field(default_factory=WorkerSettings)
    upgrade: UpgradeSettings = Field(default_factory=UpgradeSettings)
    factory: FactorySettings = Field(default_factory=FactorySettings)
    runner: RunnerSettings = Field(default_factory=RunnerSettings)
    artifact_store: ArtifactStoreSettings = Field(default_factory=ArtifactStoreSettings)
    # the factory's own pools, owned by the factory project alone (`factory.runner_pool` names the one it runs on);
    # every other project declares its own in its `.fact/project.yaml`
    pools: list[RunnerPoolSettings] = Field(default_factory=lambda: [RunnerPoolSettings(name=DEFAULT_POOL)])
    projects: list[ProjectRef] = Field(default_factory=list)  # deprecated: only imported into the DB registry once

    @field_validator("pools")
    @classmethod
    def _unique_pools(cls, pools: list[RunnerPoolSettings]) -> list[RunnerPoolSettings]:
        check_pools(pools)
        return pools

    @model_validator(mode="after")
    def _factory_pool_defined(self) -> Settings:
        if self.pool(self.factory.runner_pool) is None:
            defined = ", ".join(p.name for p in self.pools)
            msg = f"factory.runner_pool {self.factory.runner_pool!r} is not one of the factory's pools ({defined})"
            raise ValueError(msg)
        return self

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, v: object) -> object:
        return v.upper() if isinstance(v, str) else v

    @field_validator("data_dir")
    @classmethod
    def _expand_home(cls, v: Path) -> Path:
        return v.expanduser()

    def pool(self, name: str) -> RunnerPoolSettings | None:
        """Return the factory's own pool named `name` (not keyed); None when the factory settings define none by it."""
        return next((p for p in self.pools if p.name == name), None)

    def is_dev_environment(self) -> bool:
        return self.env in (AppEnv.LOCAL, AppEnv.TEST, AppEnv.DEV)

    @property
    def effective_log_level(self) -> str:
        if self.log_level:
            return self.log_level
        return "DEBUG" if self.env in (AppEnv.LOCAL, AppEnv.DEV) else "INFO"

    @property
    def api_url(self) -> str:
        """Base URL clients use to reach the API: `api.url`, else from host and port (a wildcard host is loopback)."""
        if self.api.url:
            return self.api.url.rstrip("/")
        host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(self.api.host, self.api.host)  # noqa: S104
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"  # IPv6 literal
        return f"http://{host}:{self.api.port}"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "fact.db"

    @property
    def temporal_db_path(self) -> Path:
        return self.data_dir / "temporal.db"

    @property
    def artifacts_dir(self) -> Path:
        return self.data_dir / "artifacts"

    @property
    def workspaces_dir(self) -> Path:
        return self.data_dir / "workspaces"

    @property
    def pinned_dir(self) -> Path:
        return self.data_dir / "pinned"

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,  # noqa: ARG003
        dotenv_settings: PydanticBaseSettingsSource,  # noqa: ARG003
        file_secret_settings: PydanticBaseSettingsSource,  # noqa: ARG003
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        base = config_file()
        overlay = base.with_name(f"{base.stem}.{_resolve_env()}{base.suffix}")
        # Highest priority first. Missing YAML files are skipped by YamlConfigSettingsSource.
        return (
            init_settings,
            EnvSettingsSource(settings_cls),
            DotEnvSettingsSource(settings_cls, env_file=_dotenv_path()),
            _ExpandingYamlSource(settings_cls, yaml_file=overlay),
            _ExpandingYamlSource(settings_cls, yaml_file=base),
        )


_settings_class: type[Settings] = Settings
_settings_instance: Settings | None = None


def override_settings_class(new_class: type[Settings]) -> None:
    """Let an app (API, worker) load its own `Settings` subclass. Call once, before the first `get_settings()`."""
    global _settings_class  # noqa: PLW0603
    if _settings_instance is not None:
        msg = "Settings already loaded; cannot override the class"
        raise RuntimeError(msg)
    if _settings_class is not Settings:
        msg = "Settings class can only be overridden once"
        raise RuntimeError(msg)
    _settings_class = new_class


def get_settings() -> Settings:
    global _settings_instance  # noqa: PLW0603
    if _settings_instance is None:
        _settings_instance = _settings_class()
    return _settings_instance


def reset_settings() -> None:
    """Drop the cached instance and any class override so the next `get_settings()` reloads (for tests)."""
    global _settings_class, _settings_instance  # noqa: PLW0603
    _settings_class = Settings
    _settings_instance = None
