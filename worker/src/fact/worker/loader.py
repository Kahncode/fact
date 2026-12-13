"""
Load each project's workflows from its home repository, pinned to one SHA.

For a project: ask the home repository for its default branch's SHA (`git ls-remote`), clone it and check that SHA
out detached at `pinned_dir/projects/<project>/<sha>` (reused when it is already there), and import
`.fact/workflows/*.py` under module names unique to the project and SHA. The modules are found by a meta path finder,
so the workflow sandbox can import them again by name. Its project hooks, `.fact/hooks/*.py`, are imported next, as
`fact_project_<project>_<sha>.hooks.<stem>` beside its workflow modules (`fact.sdk.check_hooks`), so a hook imports
the very workflow classes its version registers; the `fact.hook` workflow calls them (`hook_workflow.py`). A version's `runner_pool` names one of its own pools (`pools`,
keyed `<project>/<pool>`; the factory project's are the factory settings'). A runner runs the pool as its entry for it
says (`runner.pools`, else `docker`): run `docker`, it builds the sandbox images its workflows name (`sandboxes.py`); a
version whose images cannot be built is refused like a broken workflow.
A version whose `.fact/project.yaml` declares a `fact` range excluding this fact version is refused before its
workflows are imported, and so is one that fails the rest of `fact.sdk.check` (`python -m fact.sdk.check`): a workflow
importing more of fact than `fact.sdk`, a prompt or script it names missing, an invalid step declaration. A runner refuses a version whose harnesses reference a secret its environment does not supply
(`fact.worker.secrets`), a `machine` refusal. A version's config version is the git tree hash of `.fact/` at its SHA, so commits outside
`.fact/` keep it, and its build id is `<factory SHA[:12]>+<config version>`.
"""

import os
import re
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from fact.core.activity_contract import workflow_queue
from fact.core.factory_project import PROJECT_NAME, is_factory
from fact.core.generations import version_id
from fact.core.logging import get_logger
from fact.core.pools import DEFAULT_POOL, RunnerPoolSettings
from fact.core.project_config import (
    FACT_DIR,
    ProjectConfig,
    RepositoryConfig,
    for_project,
    project_pool,
)
from fact.core.refusals import RefusalClass
from fact.core.runner_settings import RunnerPool
from fact.core.settings import REPO_ROOT, Settings, get_settings
from fact.sdk.base import FactWorkflow
from fact.sdk.hooks import Hook
from fact.worker.git_push import run_git
from fact.worker.load_errors import IncompatibleProjectError, WorkflowLoadError, git_error
from fact.worker.runners.workspace_files import make_writable_and_retry
from fact.worker.secrets import check_secrets, runner_secrets
from fact.worker.version_checks import check_range, pool_of, project_config_of, sandbox_images, sandbox_names
from fact.worker.workflow_imports import checked_workflows
from temporalio.worker.workflow_sandbox import SandboxedWorkflowRunner, SandboxRestrictions

log = get_logger(__name__)

UNKNOWN_FACTORY = "unknown"  # the factory is not a git checkout
_PROJECT = re.compile(PROJECT_NAME)
_SHA = re.compile(r"^[0-9a-f]{40}$")
_TREE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")  # SHA-1, or SHA-256 in a repository using it
# Imported outside the sandbox and shared with it: the SDK (and the core types it uses), pydantic, rich (logging).
SANDBOX_PASSTHROUGH = ("fact", "pydantic", "pydantic_core", "rich")

RemoteUrl = Callable[[str], str]  # `owner/repo` to its clone URL


@dataclass(frozen=True)
class ProjectWorkflows:
    project: str
    home: str  # owner/repo
    home_sha: str
    checkout: Path
    version: str  # `<factory SHA[:12]>+<config version>`: the worker deployment build id
    workflows: tuple[type[FactWorkflow], ...]
    # the project's own pool its `.fact/project.yaml` names, keyed `<project>/<pool>`, and its own default sandbox
    pool: RunnerPoolSettings = field(default_factory=lambda: RunnerPoolSettings(name=DEFAULT_POOL))
    sandbox_images: Mapping[str, str] = field(default_factory=dict)  # sandbox name -> image tag (run `docker`)
    config_version: str = ""  # the git tree hash of `.fact/` at `home_sha`
    default_sandbox: str | None = None  # for a workflow naming no sandbox (run `docker`)
    repositories: tuple[RepositoryConfig, ...] = ()  # those its `.fact/project.yaml` lists
    hooks: Mapping[str, Hook] = field(default_factory=dict)  # its project hooks by name (`.fact/hooks/<hook>.py`)
    # how this machine runs `pool`: its runner's entry for it (`runner.pools`), else a default one (`docker`, fact's
    # default limits), as a `github` pool's job runs it; the control worker runs nothing
    run: RunnerPool | None = None

    @property
    def run_as(self) -> RunnerPool:
        """How this machine runs the version's pool: `run`, else a default entry (`docker`, fact's default limits)."""
        return self.run if self.run is not None else RunnerPool(pool=self.pool.name)

    @property
    def task_queue(self) -> str:
        return workflow_queue(self.project)

    @property
    def deployment_name(self) -> str:
        return self.task_queue


def sandbox_runner() -> SandboxedWorkflowRunner:
    return SandboxedWorkflowRunner(
        restrictions=SandboxRestrictions.default.with_passthrough_modules(*SANDBOX_PASSTHROUGH)
    )


async def _git(args: list[str], cwd: Path) -> str:
    code, lines = await run_git(args, cwd)
    if code != 0:
        raise git_error(args, cwd, code, lines)
    return "\n".join(lines).strip()


FACTORY_SHA_VAR = "FACT_FACTORY_SHA"  # the SHA an image was built from, which has no `.git` (`docs/deploy.md`)


async def factory_sha(root: Path = REPO_ROOT) -> str:
    """Return `FACT_FACTORY_SHA` when set, else the factory checkout's HEAD SHA, or `unknown` when it is neither."""
    if _SHA.match(pinned := os.environ.get(FACTORY_SHA_VAR, "").strip()):
        return pinned
    code, lines = await run_git(["rev-parse", "--verify", "HEAD"], root)
    sha = lines[0].strip() if code == 0 and lines else ""
    if not _SHA.match(sha):
        log.warning("factory_sha_unknown", root=str(root))
        return UNKNOWN_FACTORY
    return sha


async def default_branch_sha(url: str, cwd: Path) -> str:
    """Return the SHA the remote's `HEAD` (its default branch) points at."""
    for line in (await _git(["ls-remote", url, "HEAD"], cwd)).splitlines():
        sha, _, ref = line.partition("\t")
        if ref.strip() == "HEAD" and _SHA.match(sha):
            return sha
    msg = f"{url} has no default branch (empty repository?): push a default branch with its {FACT_DIR}/ folder"
    raise WorkflowLoadError(msg, refusal_class=RefusalClass.PROJECT)


async def pinned_checkout(url: str, pinned_dir: Path, project: str, sha: str) -> Path:
    """Create, or reuse, a clone of `url` detached at `sha`, at `pinned_dir/projects/<project>/<sha>`."""
    path = pinned_dir / "projects" / project / sha
    if (path / ".git").exists():
        code, lines = await run_git(["rev-parse", "HEAD"], path)
        if code == 0 and lines and lines[0].strip() == sha:
            return path
        log.warning("pinned_checkout_replaced", project=project, path=str(path))
    # A leading dot: never a SHA, so a clone cut short is never taken; the pid: two workers never share one folder.
    # The short SHA keeps the clone's own paths (its pack files) under Windows' 260-character limit.
    partial = path.with_name(f".{sha[:12]}.{os.getpid()}.clone")
    for stale in (partial, path):
        if stale.exists():
            shutil.rmtree(stale, onexc=make_writable_and_retry)
    path.parent.mkdir(parents=True, exist_ok=True)
    await _git(["clone", "--no-checkout", url, str(partial)], path.parent)
    await _git(["checkout", "--detach", sha], partial)
    try:
        partial.rename(path)
    except OSError:  # another worker's clone of the same SHA landed first: take it
        if not (path / ".git").exists():
            raise
        shutil.rmtree(partial, onexc=make_writable_and_retry)
    return path


async def load_project(  # noqa: PLR0913
    project: str,
    home: str,
    remote_url: RemoteUrl,
    pinned_dir: Path,
    factory: str,
    *,
    sha: str | None = None,
    settings: Settings | None = None,
    build_sandboxes: bool = True,
) -> ProjectWorkflows:
    """
    Load `project`'s workflows from a checkout of its home repository at `sha`.

    Without `sha`, the home repository's default-branch SHA now (a generation's first start, or no generation). Its
    pool is the one of its own pools its config names (the factory project's: the factory's). A runner
    (`build_sandboxes`) running the pool `docker` builds or finds its sandbox images; the control worker never runs a
    container and needs no Docker (`docs/spec/09-runners-and-harnesses.md`).
    """
    if not _PROJECT.match(project):
        msg = f"invalid project name {project!r}"
        raise WorkflowLoadError(msg)
    if sha is not None and not _SHA.match(sha):
        msg = f"invalid home SHA {sha!r} for project {project!r}"
        raise WorkflowLoadError(msg)
    url = remote_url(home)
    pinned_dir.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 - one directory, instant
    if sha is None:
        sha = await default_branch_sha(url, pinned_dir)
    try:
        checkout = await pinned_checkout(url, pinned_dir, project, sha)
        config_version = await config_version_of(checkout, sha)
        return await load_checkout(
            project, home, checkout, (sha, config_version, factory), settings, build_sandboxes=build_sandboxes
        )
    except WorkflowLoadError as exc:
        exc.home_sha = sha
        raise


async def load_checkout(  # noqa: PLR0913 - options are keyword-only
    project: str,
    home: str,
    checkout: Path,
    shas: tuple[str, str, str],
    settings: Settings | None,
    *,
    build_sandboxes: bool = True,
    secrets: Mapping[str, str] | None = None,
) -> ProjectWorkflows:
    """
    Check and import the `.fact/` of `checkout` at (home SHA, config version, factory SHA).

    A runner (`build_sandboxes`) runs the pool as its entry for it says (`runner.pools`, else `docker`): run `docker`,
    it checks each sandbox's folder exists and builds its images; `local`, none. On a `github` pool the folders are
    checked, and the job builds the images itself, from the home SHA.
    A runner checks its environment supplies every secret the harnesses reference: `secrets`, else (`build_sandboxes`)
    its own for the version's pool (`fact.worker.secrets.runner_secrets`: the pool's env file, its `.env`, its
    environment); the control worker runs no harness and checks none.
    """
    sha, config_version, factory = shas
    config: ProjectConfig | None = None
    try:
        settings = settings or get_settings()
        config = project_config_of(checkout, factory=is_factory(project))
        if config is not None:
            config = for_project(project, config, settings)
        check_range(config)
        pool = pool_of(project, config)
        run = settings.runner.entry(pool.name) if build_sandboxes else None  # a runner runs a pool as its entry says
        docker = build_sandboxes and pool.runner_workflow is None and (run is None or run.type == "docker")
        default_sandbox = config.default_sandbox if config is not None else None
        workflows, hooks = checked_workflows(project, checkout, sha, config)
        if secrets is not None or build_sandboxes:
            check_secrets(project, workflows, runner_secrets(pool.name) if secrets is None else secrets)
        images: Mapping[str, str] = {}
        if docker or pool.runner_workflow is not None:  # a `github` pool's job builds its images itself
            names = sandbox_names(project, checkout, default_sandbox, workflows)
            images = await sandbox_images(project, checkout, names) if docker else {}
    except WorkflowLoadError as exc:
        exc.pool = exc.pool or (project_pool(project, config).name if config is not None else "")
        raise
    names = [cls.__name__ for cls in workflows]
    log.info(
        "project_workflows_loaded",
        project=project,
        home_sha=sha,
        config_version=config_version,
        workflows=names,
        checkout=str(checkout),
    )
    version = version_id(factory, config_version)
    repositories = tuple(config.repositories) if config is not None else ()
    return ProjectWorkflows(
        project,
        home,
        sha,
        checkout,
        version,
        workflows,
        pool,
        images,
        config_version,
        default_sandbox,
        repositories,
        hooks,
        run=run,
    )


async def config_tree(url: str, checkout: Path, sha: str) -> str:
    """
    Return the `.fact/` tree hash at `sha`, fetched into an existing clone of the home: no checkout, nothing imported.

    `sha` is the default branch's head (`default_branch_sha`), so fetching the remote's `HEAD` brings it.
    """
    await _git(["fetch", "--quiet", url, "HEAD"], checkout)
    return await config_version_of(checkout, sha)


async def config_version_of(checkout: Path, sha: str) -> str:
    """Return the git tree hash of `.fact/` at `sha`: the same for every commit that leaves `.fact/` as it is."""
    code, lines = await run_git(["rev-parse", "--verify", "--quiet", f"{sha}:{FACT_DIR}"], checkout)
    tree = lines[0].strip() if code == 0 and lines else ""
    if _TREE.match(tree):
        return tree
    await _git(["rev-parse", "--verify", f"{sha}^{{commit}}"], checkout)  # a commit it lacks is git's to say
    msg = f"{checkout}: no {FACT_DIR}/ folder at {sha}: add one to the home's default branch (`fact.sdk.check`)"
    raise IncompatibleProjectError(msg)
