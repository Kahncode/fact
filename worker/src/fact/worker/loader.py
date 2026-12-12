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

import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import os
import re
import shutil
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

from fact.core.activity_contract import workflow_queue
from fact.core.factory_project import PROJECT_NAME, is_factory
from fact.core.generations import SHORT_SHA, version_id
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
from fact.sdk import check
from fact.sdk.base import FactWorkflow
from fact.sdk.check_hooks import hook_file_problems, hook_problems, import_hooks
from fact.sdk.check_workflows import workflow_name
from fact.sdk.hooks import Hook
from fact.worker.git_push import run_git
from fact.worker.load_errors import IncompatibleProjectError, WorkflowLoadError, git_error
from fact.worker.runners.workspace_files import make_writable_and_retry
from fact.worker.secrets import check_secrets, runner_secrets
from fact.worker.version_checks import check_range, pool_of, project_config_of, sandbox_images, sandbox_names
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
    # The short SHA keeps the clone's own paths (its pack files) under Windows' 260-character limit while it is made;
    # renamed to the full SHA they can pass it (a deep data_dir), so the clone keeps `core.longpaths` (Git for
    # Windows reads them all; elsewhere git ignores the key), else git finds no commit in it.
    partial = path.with_name(f".{sha[:12]}.{os.getpid()}.clone")
    for stale in (partial, path):
        if stale.exists():
            shutil.rmtree(stale, onexc=make_writable_and_retry)
    path.parent.mkdir(parents=True, exist_ok=True)
    await _git(["clone", "--no-checkout", "--config", "core.longpaths=true", url, str(partial)], path.parent)
    await _git(["checkout", "--detach", sha], partial)
    try:
        partial.rename(path)
    except OSError:  # another worker's clone of the same SHA landed first: take it
        if not (path / ".git").exists():
            raise
        shutil.rmtree(partial, onexc=make_writable_and_retry)
    return path


class _WorkflowFinder(importlib.abc.MetaPathFinder):
    """Finds the loaded workflow modules by their unique names, in the host and inside the workflow sandbox."""

    def __init__(self) -> None:
        self.files: dict[str, Path] = {}

    def find_spec(
        self,
        fullname: str,
        path: Sequence[str] | None = None,  # noqa: ARG002
        target: ModuleType | None = None,  # noqa: ARG002
    ) -> importlib.machinery.ModuleSpec | None:
        file = self.files.get(fullname)
        return importlib.util.spec_from_file_location(fullname, file) if file else None


_FINDER = _WorkflowFinder()


def _ident(text: str) -> str:
    return re.sub(r"\W", "_", text)


def module_name(project: str, sha: str, file: Path) -> str:
    return f"fact_workflows_{_ident(project)}_{sha[:SHORT_SHA]}_{_ident(file.stem)}"


def _import(name: str, file: Path) -> ModuleType:
    if _FINDER not in sys.meta_path:
        sys.meta_path.append(_FINDER)
    if _FINDER.files.get(name, file) != file:
        msg = f"{file}: its module name {name} is taken by {_FINDER.files[name]}; rename one of them"
        raise WorkflowLoadError(msg)
    _FINDER.files[name] = file
    try:
        return importlib.import_module(name)
    except Exception as exc:
        sys.modules.pop(name, None)
        del _FINDER.files[name]
        msg = f"{file}: {type(exc).__name__}: {exc}"
        fact_dir = next((p for p in file.parents if p.name == FACT_DIR), file.parent)
        problem = check.import_problem(fact_dir, file, exc)  # "the workflows import" is part of the check
        raise IncompatibleProjectError(msg, file=problem.where, line=problem.line) from exc


def load_workflows(project: str, checkout: Path, sha: str) -> tuple[type[FactWorkflow], ...]:
    """Import every `.fact/workflows/*.py` of the checkout (sorted, `_`-prefixed files skipped)."""
    found: list[type[FactWorkflow]] = []
    for file in check.workflow_files(checkout / FACT_DIR):
        found.extend(check.workflow_classes(_import(module_name(project, sha, file), file)))
    return tuple(found)


def package_name(project: str, sha: str) -> str:
    """Return the package a version's hooks are imported under, beside its workflow modules."""
    return f"fact_project_{_ident(project)}_{sha[:SHORT_SHA]}"


def load_hooks(
    project: str, checkout: Path, sha: str, workflows: Sequence[type[FactWorkflow]]
) -> tuple[dict[str, Hook], list[check.Problem]]:
    """Import every `.fact/hooks/*.py` of the checkout and check them (`fact.sdk.check_hooks`); the hooks and problems."""
    fact_dir = checkout / FACT_DIR
    modules = {file.stem: sys.modules[module_name(project, sha, file)] for file in check.workflow_files(fact_dir)}
    hooks, problems = import_hooks(fact_dir, package_name(project, sha), modules)
    names = [workflow_name(cls) for cls in workflows]
    return hooks, problems or hook_problems(fact_dir, hooks, names, factory=is_factory(project))


def _refuse(project: str, problems: list[check.Problem]) -> None:
    """Refuse the version when `fact.sdk.check` found problems, naming each one."""
    if problems:
        msg = f"project {project}: {FACT_DIR}/ fails fact.sdk.check: " + "; ".join(str(p) for p in problems)
        first = next((p for p in problems if p.line is not None), problems[0])  # where to look first
        file = first.where if first.where.startswith(f"{FACT_DIR}/") else None  # a file, not a workflow's name
        raise IncompatibleProjectError(msg, file=file, line=first.line if file else None)


def checked_workflows(
    project: str, checkout: Path, sha: str, config: ProjectConfig | None
) -> tuple[tuple[type[FactWorkflow], ...], dict[str, Hook]]:
    """
    Check the workflow and hook files, load them, then check what they declare (`fact.sdk.check`); refuse on a problem.

    The workflows and the hooks by name.
    """
    fact_dir = checkout / FACT_DIR
    static = check.repo_config_problems(fact_dir) + check.static_problems(fact_dir) + hook_file_problems(fact_dir)
    _refuse(project, static)
    workflows = load_workflows(project, checkout, sha)
    problems = check.workflow_problems(workflows, fact_dir)
    if config is not None:
        problems += check.config_names_problems(config, workflows)
    _refuse(project, problems)
    hooks, problems = load_hooks(project, checkout, sha, workflows)
    _refuse(project, problems)
    return workflows, hooks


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
