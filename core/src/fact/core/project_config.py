"""Project config: `.fact/project.yaml` in a project's home repository and `.fact/repo.yaml` in each repository."""

from pathlib import Path, PurePosixPath
from typing import Any, Literal

import yaml
from fact.core.experiments import ExperimentConfig
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.pools import DEFAULT_POOL, POOL_NAME, RunnerPoolSettings
from fact.core.settings import Settings
from fact.core.step_defaults import StepDefaultsConfig
from fact.core.types import DEFAULT_ROUTE, Route
from fact.core.version import VERSION, in_range, parse_range
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

FACT_DIR = ".fact"
PROJECT_FILE = "project.yaml"
REPO_FILE = "repo.yaml"

Command = list[str]  # an argv list, never a shell string
# a folder under `.fact/sandboxes/`, and a path component of its Docker image tag: Docker's own pattern for one
SANDBOX_NAME = r"^[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*$"
MOVED_TO_POOL = (
    "runner_pool names a runner pool of the factory settings (`runner_pool: <name>`): kind, max_concurrent_runs and "
    "the docker limits are the pool's, under `pools` in fact.yaml, and default_sandbox is the project's own "
    "top-level `default_sandbox`"
)


class ConfigError(ValueError):
    """A config file is missing, unreadable or invalid. The message names the file and the field."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RepositoryConfig(_Model):
    full_name: str  # GitHub "owner/repo"
    role: str
    default_branch: str = "main"
    merge_order: int = 0


class TaskSourceConfig(_Model):
    """Where the project's tracker tasks live: the issues of one GitHub repository."""

    kind: Literal["github"]
    repo: str  # the repository whose issues are the tasks, "owner/repo"


class WorkflowsConfig(_Model):
    """
    The project's default workflow, which a task no workflow file serves runs, and its planning workflow.

    Which tasks each workflow serves is in its own file, `.fact/workflows/<name>.yaml` (`fact.core.workflow_config`).
    `plan` is the workflow Plan and New task start (`docs/spec/08-planning.md`, The planner), named explicitly as a
    scheduled task names its own; None: the project has no planner.
    """

    default: str
    plan: str | None = None


class PlanningConfig(_Model):
    """
    What a planning run may push straight to the default branch (`docs/spec/08-planning.md`, The planner).

    `direct_paths` are globs over repository paths, matched whole (`PurePosixPath.full_match`): `*` stays within one
    folder, `**` spans any number, so `*.md` is a top-level file and `docs/**` everything under `docs/`.
    """

    direct_paths: list[str] = []


def planning_path_allowed(path: str, globs: list[str]) -> bool:
    """Whether a planning run may push a commit touching `path` (repository-relative, `/`-separated)."""
    return any(PurePosixPath(path).full_match(glob) for glob in globs)


class ProjectConfig(_Model):
    name: str
    fact: str  # the fact versions the project works with, a semver range such as "~0.1" (`fact.core.version`)
    repositories: list[RepositoryConfig] = Field(min_length=1)
    task_source: TaskSourceConfig | None = None  # None: the project has internal tasks only (`.fact/schedules/`)
    runner_pool: str = Field(default=DEFAULT_POOL, pattern=POOL_NAME)  # a pool of the factory settings, by name
    # the sandbox (`.fact/sandboxes/<name>/`) of a workflow naming none, on a `docker` pool
    default_sandbox: str | None = Field(default=None, pattern=SANDBOX_NAME)
    budget_usd_per_day: float | None = Field(default=None, ge=0)
    merge_policy: Literal["human"] = "human"
    workflows: WorkflowsConfig
    # harness and model of every agent step no workflow file stage sets (`fact.worker.routing`)
    defaults: Route = DEFAULT_ROUTE
    step_defaults: StepDefaultsConfig = StepDefaultsConfig()  # overrides of the SDK's step limits
    experiments: dict[str, ExperimentConfig] = {}  # each run gets a variant or the default of every one
    planning: PlanningConfig = PlanningConfig()  # the paths a planning run pushes to the default branch

    @field_validator("runner_pool", mode="before")
    @classmethod
    def _pool_by_name(cls, value: object) -> object:
        """Refuse a mapping, an old file: the pool's own fields moved to the factory settings."""
        if isinstance(value, dict):
            raise ValueError(MOVED_TO_POOL)  # noqa: TRY004 - pydantic reports a ValueError as a field error
        return value

    @property
    def default_workflow(self) -> str | None:
        """The workflow of a task no workflow file serves; None for a factory project declaring none."""
        return self.workflows.default if self.workflows is not None else None

    @field_validator("defaults", mode="before")
    @classmethod
    def _defaults_fill_in(cls, value: object) -> object:
        """Either field may be left out: it keeps the built-in default."""
        return {**DEFAULT_ROUTE.model_dump(), **value} if isinstance(value, dict) else value

    @field_validator("fact")
    @classmethod
    def _valid_range(cls, value: str) -> str:
        parse_range(value)
        return value


class FactoryProjectConfig(ProjectConfig):
    """
    The factory project's `project.yaml` (`factory/.fact/`, `fact.core.factory_project`), which ships with fact.

    No repositories (each run works on its subject's) and no default workflow until it has workflows. It is not a file
    projects write, so the published `project.yaml` schema (the SDK API snapshot) stays `ProjectConfig`'s.
    """

    repositories: list[RepositoryConfig] = []
    workflows: WorkflowsConfig | None = None


def incompatible(config: ProjectConfig, version: str = VERSION) -> str:
    """Why this fact cannot run the project: its `fact` range excludes `version`; "" when it includes it."""
    if in_range(config.fact, version):
        return ""
    return (
        f"project {config.name} declares fact {config.fact!r} in {FACT_DIR}/{PROJECT_FILE}, but this is fact {version}"
    )


def for_project(name: str, config: ProjectConfig, settings: Settings) -> ProjectConfig:
    """
    Return the config project `name` runs by: its file as it is, except the factory project's runner pool.

    The factory project has no `project.yaml` a person edits, so its pool is the factory setting
    `factory.runner_pool`.
    """
    if name != FACTORY_PROJECT:
        return config
    return config.model_copy(update={"runner_pool": settings.factory.runner_pool})


def project_pool(config: ProjectConfig, settings: Settings) -> RunnerPoolSettings:
    """Return the runner pool the project names; `ConfigError` names it when the factory settings define none."""
    pool = settings.pool(config.runner_pool)
    if pool is None:
        defined = ", ".join(p.name for p in settings.pools)
        where = (
            "the factory setting factory.runner_pool"
            if isinstance(config, FactoryProjectConfig)
            else f"{FACT_DIR}/{PROJECT_FILE}"
        )
        msg = (
            f"project {config.name} names runner pool {config.runner_pool!r} in {where}, which the "
            f"factory settings do not define (pools: {defined})"
        )
        raise ConfigError(msg)
    return pool


class RepoConfig(_Model):
    setup: list[Command] = []
    lint: list[Command] = []
    test: list[Command] = []
    build: list[Command] = []


def _format_errors(path: Path | str, err: ValidationError) -> str:
    lines = [f"{path}: invalid config"]
    for e in err.errors():
        field = ".".join(str(p) for p in e["loc"]) or "<root>"
        lines.append(f"  {field}: {e['msg']}")
    return "\n".join(lines)


def load_config_file[T: BaseModel](path: Path, model: type[T]) -> T:
    """Load and validate one YAML config file; `ConfigError` names the file and the field."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        msg = f"{path}: file not found"
        raise ConfigError(msg) from None
    except OSError as exc:
        msg = f"{path}: cannot read file: {exc}"
        raise ConfigError(msg) from exc
    return _parse(text, str(path), model)


def _parse[T: BaseModel](text: str, path: str, model: type[T]) -> T:
    try:
        raw: Any = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        msg = f"{path}: cannot read file: {exc}"
        raise ConfigError(msg) from exc
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        msg = f"{path}: expected a mapping at the top level"
        raise ConfigError(msg)
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(_format_errors(path, exc)) from exc


def load_project_config(home_path: Path, *, factory: bool = False) -> ProjectConfig:
    """
    Load `<home_path>/.fact/project.yaml`; with `factory`, as the factory project's (`FactoryProjectConfig`).

    The caller says which by where it loads from (the factory pin's `factory/.fact`, or the registry name), never by
    the file's own `name`, so a home cannot opt out of the required repositories and default workflow.
    """
    model = FactoryProjectConfig if factory else ProjectConfig
    return load_config_file(Path(home_path) / FACT_DIR / PROJECT_FILE, model)


def load_repo_config(repo_path: Path) -> RepoConfig:
    """Load `<repo_path>/.fact/repo.yaml`."""
    return load_config_file(Path(repo_path) / FACT_DIR / REPO_FILE, RepoConfig)


def parse_config[T: BaseModel](text: str, path: str, model: type[T]) -> T:
    """Parse and validate the text of one YAML config file read elsewhere (GitHub); `path` names it in errors."""
    return _parse(text, path, model)


def parse_project_config(text: str, path: str, *, factory: bool = False) -> ProjectConfig:
    """Parse the text of a `.fact/project.yaml` read elsewhere (a run's container); `factory` as `load_project_config`."""
    return _parse(text, path, FactoryProjectConfig if factory else ProjectConfig)


def parse_repo_config(text: str, path: str) -> RepoConfig:
    """Parse the text of a `.fact/repo.yaml` read elsewhere (a run's container); `path` names it in errors."""
    return _parse(text, path, RepoConfig)
