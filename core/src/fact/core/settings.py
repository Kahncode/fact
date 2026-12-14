"""
Factory settings, lowest to highest priority: defaults, fact.yaml, fact.<env>.yaml, .env, FACT_* variables.

The factory's own runner pool is a factory setting (`pools`, `factory.runner_pool`) and serves only the factory project;
every other pool is its project's, declared in its `.fact/project.yaml` (`fact.core.pools`). How a project's tasks run
(step limits, its pools) is project config, `fact.core.project_config`, and each workflow's settings are its
`.fact/workflows/<name>.yaml`, `fact.core.workflow_config`. Which pools a runner on this machine serves, with each one's
token and slots, is `runner.pools`.
As everywhere in pydantic-settings, a real environment variable wins over the same key in `.env`.
"""

import os
from enum import StrEnum
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from fact.core.agent_selection import AgentProfiles
from fact.core.harness_spec import AgentHarnesses
from fact.core.pools import DEFAULT_POOL, RunnerPoolSettings, check_pools
from fact.core.runner_home import pool_env_file, runner_home
from fact.core.runner_settings import RunnerSettings
from fact.core.settings_sections import (
    AccessSettings,
    ApiSettings,
    ArtifactStoreSettings,
    ClaudeSettings,
    ConcurrencySettings,
    FactorySettings,
    GitHubRunnersSettings,
    InteractiveSettings,
    PostHogSettings,
    ProjectRef,
    SentrySettings,
    SupabaseSettings,
    TaskSyncSettings,
    TemporalSettings,
    UiSettings,
    UpgradeSettings,
    WorkerSettings,
)
from fact.core.settings_yaml import _ExpandingYamlSource
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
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
    ui: UiSettings = Field(default_factory=UiSettings)
    api: ApiSettings = Field(default_factory=ApiSettings)
    concurrency: ConcurrencySettings = Field(default_factory=ConcurrencySettings)
    claude: ClaudeSettings = Field(default_factory=ClaudeSettings)
    task_sync: TaskSyncSettings = Field(default_factory=TaskSyncSettings)
    interactive: InteractiveSettings = Field(default_factory=InteractiveSettings)
    access: AccessSettings = Field(default_factory=AccessSettings)
    worker: WorkerSettings = Field(default_factory=WorkerSettings)
    upgrade: UpgradeSettings = Field(default_factory=UpgradeSettings)
    factory: FactorySettings = Field(default_factory=FactorySettings)
    agent_harnesses: AgentHarnesses | None = None  # replace the instance's Claude Code declarations
    agent_profiles: AgentProfiles = Field(default_factory=dict)
    runner: RunnerSettings = Field(default_factory=RunnerSettings)
    artifact_store: ArtifactStoreSettings = Field(default_factory=ArtifactStoreSettings)
    sentry: SentrySettings = Field(default_factory=SentrySettings)
    posthog: PostHogSettings = Field(default_factory=PostHogSettings)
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
