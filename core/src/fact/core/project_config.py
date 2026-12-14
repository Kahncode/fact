"""Project config: `.fact/project.yaml` in a project's home repository and `.fact/repo.yaml` in each repository."""

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

from fact.core.benchmarks import BenchmarksConfig
from fact.core.classification import ClassifyPaths
from fact.core.config_files import _parse, load_config_file
from fact.core.experiments import ExperimentConfig, valid_name
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.pools import DEFAULT_POOL, POOL_NAME, RunnerPoolSettings, check_pools, find_pool, keyed, pool_key
from fact.core.project_extends import Extends
from fact.core.settings import Settings
from fact.core.step_defaults import StepDefaultsConfig
from fact.core.version import VERSION, in_range, parse_range, range_above
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FACT_DIR = ".fact"
PROJECT_FILE = "project.yaml"
REPO_FILE = "repo.yaml"

Command = list[str]  # an argv list, never a shell string
# a folder under `.fact/sandboxes/`, and a path component of its Docker image tag: Docker's own pattern for one
SANDBOX_NAME = r"^[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*$"
MOVED_TO_POOL = (
    "runner_pool names one of the project's own pools (`runner_pool: <name>`): type, max_concurrent_runs and the "
    "docker limits are the pool's, under `pools` in this file, and default_sandbox is the project's own top-level "
    "`default_sandbox`"
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RepositoryConfig(_Model):
    full_name: str  # GitHub "owner/repo"
    role: str
    default_branch: str = "main"
    merge_order: int = 0


class TaskSourceConfig(_Model):
    """Where the project's tracker tasks live: the issues of one GitHub repository."""

    type: Literal["github"]
    repo: str  # the repository whose issues are the tasks, "owner/repo"


class WorkflowsConfig(_Model):
    """
    The project's named workflows: its planning workflow.

    Which workflow a task's run takes is the project's `route` hook (`.fact/hooks/route.py`, `fact.core.hooks`).
    `plan` is the workflow Plan and New task start (`docs/spec/08-planning.md`, The planner), named explicitly as a
    scheduled task names its own; None: the project has no planner.
    """

    plan: str | None = None


class PlanningConfig(_Model):
    """
    What a planning run may push straight to the default branch (`docs/spec/08-planning.md`, The planner).

    `direct_paths` are globs over repository paths, matched whole (`PurePosixPath.full_match`): `*` stays within one
    folder, `**` spans any number, so `*.md` is a top-level file and `docs/**` everything under `docs/`.
    """

    direct_paths: list[str] = []


def path_allowed(path: str, globs: list[str]) -> bool:
    """Whether `path` (repository-relative, `/`-separated) matches one of `globs` whole (`PurePosixPath.full_match`)."""
    return any(PurePosixPath(path).full_match(glob) for glob in globs)


def planning_path_allowed(path: str, globs: list[str]) -> bool:
    """Whether a planning run may push a commit touching `path` (repository-relative, `/`-separated)."""
    return path_allowed(path, globs)


class ProjectConfig(_Model):
    name: str
    fact: str  # the fact versions the project works with, a semver range such as "~0.1" (`fact.core.version`)
    repositories: list[RepositoryConfig] = Field(min_length=1)
    task_source: TaskSourceConfig | None = None  # None: the project has internal tasks only (`.fact/schedules/`)
    # the project's own runner pools, any number, each serving this project alone: a name and `max_concurrent_runs`
    # (`fact.core.pools`); none declared: one pool named `local`
    pools: list[RunnerPoolSettings] = Field(default_factory=lambda: [RunnerPoolSettings(name=DEFAULT_POOL)])
    runner_pool: str = Field(default=DEFAULT_POOL, pattern=POOL_NAME)  # the pool of `pools` its runs use, by name
    # the sandbox (`.fact/sandboxes/<name>/`) of a workflow naming none, where a runner runs the pool `docker`
    default_sandbox: str | None = Field(default=None, pattern=SANDBOX_NAME)
    budget_usd_per_day: float | None = Field(default=None, ge=0)
    merge_policy: Literal["human"] = "human"
    workflows: WorkflowsConfig = WorkflowsConfig()
    step_defaults: StepDefaultsConfig = StepDefaultsConfig()  # overrides of the SDK's step limits
    experiments: dict[str, ExperimentConfig] = {}  # each run gets a variant or the default of every one
    planning: PlanningConfig = PlanningConfig()  # the paths a planning run pushes to the default branch
    # the project's classify paths, added to every `ChangeSet`'s own `ClassifyRules` paths (`RunInput.classify`)
    classify: ClassifyPaths = ClassifyPaths()
    # the base its `.fact/` is laid over: `stock` (fact's own `.fact/` at the factory SHA) or a repository at a ref;
    # None: its `.fact/` is the whole of it (`docs/spec/06-workflow-authoring.md`, Shared workflows: `extends`)
    extends: Extends | None = None
    # how its benchmark tasks are replayed (`fact.core.benchmarks`): repetitions per point, scorers, the fill triggers
    benchmarks: BenchmarksConfig = BenchmarksConfig()

    @field_validator("experiments")
    @classmethod
    def _experiment_names(cls, value: dict[str, ExperimentConfig]) -> dict[str, ExperimentConfig]:
        """Refuse an experiment name no task key holds: it is part of its analysis task's key: lowercase letters, digits, `-` and `_`."""
        if bad := [name for name in value if not valid_name(name)]:
            msg = f"{', '.join(bad)}: an experiment's name holds only lowercase letters, digits, - and _"
            raise ValueError(msg)
        return value

    @field_validator("runner_pool", mode="before")
    @classmethod
    def _pool_by_name(cls, value: object) -> object:
        """Refuse a mapping, an old file: the pool's own fields are its entry under `pools`."""
        if isinstance(value, dict):
            raise ValueError(MOVED_TO_POOL)  # noqa: TRY004 - pydantic reports a ValueError as a field error
        return value

    @field_validator("pools")
    @classmethod
    def _valid_pools(cls, pools: list[RunnerPoolSettings]) -> list[RunnerPoolSettings]:
        """Refuse an empty list and two pools of one name."""
        if not pools:
            msg = "declare at least one pool (none declared: the project has one pool named `local`)"
            raise ValueError(msg)
        check_pools(pools)
        return pools

    @model_validator(mode="after")
    def _runner_pool_declared(self) -> ProjectConfig:
        """Refuse a `runner_pool` naming none of the project's own pools."""
        if find_pool(self.pools, self.runner_pool) is None:
            declared = ", ".join(p.name for p in self.pools)
            msg = f"runner_pool {self.runner_pool!r} names none of the project's pools (pools: {declared})"
            raise ValueError(msg)
        return self

    @field_validator("fact")
    @classmethod
    def _valid_range(cls, value: str) -> str:
        parse_range(value)
        return value


class FactoryProjectConfig(ProjectConfig):
    """
    The factory project's `project.yaml` (`factory/.fact/`, `fact.core.factory_project`), which ships with fact.

    No repositories: each run works on its subject's. It is not a file projects write, so the published `project.yaml` schema (the SDK API snapshot) stays `ProjectConfig`'s.
    """

    repositories: list[RepositoryConfig] = []


@dataclass(frozen=True)
class RangeMismatch:
    """A `fact` range excluding this version: `below` it (the project's to move) or `above` it (upgrade the factory)."""

    direction: Literal["below", "above"]
    reason: str

    def __str__(self) -> str:
        """Return the reason."""
        return self.reason


def incompatible(config: ProjectConfig, version: str = VERSION) -> RangeMismatch | None:
    """
    Why this fact cannot run the project: its `fact` range excludes `version`; None when it includes it.

    `above` when the range only allows newer versions than `version` (the factory is the one to upgrade), else
    `below` (the factory moved past it: the project moves its range and its workflows).
    """
    if in_range(config.fact, version):
        return None
    where = f"{FACT_DIR}/{PROJECT_FILE}"
    if range_above(config.fact, version):
        reason = (
            f"project {config.name} declares fact {config.fact!r} in {where}, newer than this factory's fact "
            f"{version}: upgrade the factory to a version its range includes"
        )
        return RangeMismatch("above", reason)
    reason = (
        f"project {config.name} declares fact {config.fact!r} in {where}; this factory runs fact {version}: move "
        f"its range in {where} and its workflows to it"
    )
    return RangeMismatch("below", reason)


def for_project(name: str, config: ProjectConfig, settings: Settings) -> ProjectConfig:
    """
    Return the config project `name` runs by: its file as it is, except the factory project's runner pools.

    The factory project has no `project.yaml` a person edits, so its pools are the factory's own, `pools` and
    `factory.runner_pool` of the factory settings.
    """
    if name != FACTORY_PROJECT:
        return config
    return config.model_copy(update={"pools": list(settings.pools), "runner_pool": settings.factory.runner_pool})


def project_pools(project: str, config: ProjectConfig | None) -> list[RunnerPoolSettings]:
    """Return every pool `project` declares, keyed `<project>/<pool>` (`fact.core.pools.keyed`); one `local` without a config."""
    pools = config.pools if config is not None else [RunnerPoolSettings(name=DEFAULT_POOL)]
    return [keyed(project, p) for p in pools]


def project_pool(project: str, config: ProjectConfig | None) -> RunnerPoolSettings:
    """Return the pool `project`'s runs use (its `runner_pool`), keyed; its `local` pool without a config."""
    name = config.runner_pool if config is not None else DEFAULT_POOL
    found = find_pool(project_pools(project, config), pool_key(project, name))
    assert found is not None  # noqa: S101 - the config refuses a `runner_pool` naming none of its pools
    return found


class RepoConfig(_Model):
    setup: list[Command] = []
    lint: list[Command] = []
    test: list[Command] = []
    build: list[Command] = []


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


def parse_project_config(text: str, path: str, *, factory: bool = False) -> ProjectConfig:
    """Parse the text of a `.fact/project.yaml` read elsewhere (a run's container); `factory` as `load_project_config`."""
    return _parse(text, path, FactoryProjectConfig if factory else ProjectConfig)


class _RepositoriesOnly(BaseModel):
    """The `repositories` of a `.fact/project.yaml`, every other key ignored (`parse_project_repositories`)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    repositories: list[RepositoryConfig] = []


def parse_project_repositories(text: str, path: str) -> list[RepositoryConfig]:
    """
    Parse only the `repositories` of a `.fact/project.yaml`, so a file written for another fact version still names them.

    The `fact_check` check asks it whether a clone is fact's own repository: a branch that renames or adds a key of its
    `project.yaml` (a breaking SDK change) is still checked by its own SDK, not by fact `main`'s, which rejects the key.
    """
    return _parse(text, path, _RepositoriesOnly).repositories


def parse_repo_config(text: str, path: str) -> RepoConfig:
    """Parse the text of a `.fact/repo.yaml` read elsewhere (a run's container); `path` names it in errors."""
    return _parse(text, path, RepoConfig)
