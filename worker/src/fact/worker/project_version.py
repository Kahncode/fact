"""A project version as a worker loaded it (`fact.worker.loader`): its home SHA, build id, workflows and what they need."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from fact.core.activity_contract import workflow_queue
from fact.core.builtin_workflows import builtin_queue
from fact.core.pools import DEFAULT_POOL, RunnerPoolSettings
from fact.core.project_config import RepositoryConfig
from fact.core.runner_settings import RunnerPool
from fact.sdk.base import FactWorkflow
from fact.sdk.hooks import Hook
from fact.worker.bases import BaseVersion


@dataclass(frozen=True)
class ProjectWorkflows:
    project: str
    home: str  # owner/repo
    home_sha: str
    checkout: Path
    version: str  # `<factory SHA[:12]>+<config version>`: the worker deployment build id
    workflows: tuple[type[FactWorkflow], ...]
    # the pool these workers serve it on, keyed `<project>/<pool>`: as loaded, the highest priority one served here, else
    # declared (`version_pools.served_first`); its workers on each other pool have it replaced (`version_workers.py`)
    pool: RunnerPoolSettings = field(default_factory=lambda: RunnerPoolSettings(name=DEFAULT_POOL))
    sandbox_images: Mapping[str, str] = field(default_factory=dict)  # sandbox name -> image tag (run `docker`)
    config_version: str = ""  # the git tree hash of `.fact/` at `home_sha`
    default_sandbox: str | None = None  # for a workflow naming no sandbox (run `docker`)
    repositories: tuple[RepositoryConfig, ...] = ()  # those its `.fact/project.yaml` lists
    hooks: Mapping[str, Hook] = field(default_factory=dict)  # its project hooks by name (`.fact/hooks/<hook>.py`)
    # how this machine runs `pool`: its runner's entry for it (`runner.pools`), else a default one (`docker`, fact's
    # default limits), as a `github` pool's job runs it; the control worker runs nothing
    run: RunnerPool | None = None
    # the base its `.fact/` is laid over (`extends`), None for none; `checkout` then holds the combined `.fact/`, the
    # home clone is `home_checkout` and `home_tree` the home's own `.fact/` tree, which `config_version` combines
    base: BaseVersion | None = None
    home_tree: str = ""
    home_checkout: Path | None = None
    # the secrets its chats' choices reference that this runner lacks (`fact.worker.version_choices`); None: unchecked
    # (the control worker)
    choices_missing: tuple[str, ...] | None = None
    # fact's built-in workflows served for `project` (`fact.worker.builtin_loader`): a deployment of their own,
    # `builtin-<project>`, beside the project's `wf-<project>`; `checkout` is fact's `builtin/` folder
    built_in: bool = False
    pools: tuple[RunnerPoolSettings, ...] = ()  # every pool its project declares, the highest priority first

    @property
    def home_clone(self) -> Path:
        """The clone of the home at `home_sha`: where a new head's `.fact/` tree is read (`config_tree`)."""
        return self.home_checkout or self.checkout

    @property
    def fact_tree(self) -> str:
        """The home's own `.fact/` tree hash: the config version, unless the version extends a base."""
        return self.home_tree or self.config_version

    @property
    def run_as(self) -> RunnerPool:
        """How this machine runs the version's pool: `run`, else a default entry (`docker`, fact's default limits)."""
        return self.run if self.run is not None else RunnerPool(pool=self.pool.name)

    @property
    def task_queue(self) -> str:
        return builtin_queue(self.project) if self.built_in else workflow_queue(self.project)

    @property
    def deployment_name(self) -> str:
        return self.task_queue
