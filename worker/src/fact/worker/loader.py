"""
Load each project's workflows from its home repository, pinned to one SHA.

For a project: ask the home repository for its default branch's SHA (`git ls-remote`), clone it and check that SHA
out detached at `pinned_dir/projects/<project>/<sha>` (reused when it is already there), and import
`.fact/workflows/*.py` under module names unique to the project and SHA. The modules are found by a meta path finder,
so the workflow sandbox can import them again by name. A version's `runner_pool` names a pool of the factory settings
(`pools`); one naming a pool they do not define is refused like an incompatible one. When its pool is `docker`, build
the sandbox images its workflows name (`sandboxes.py`); a version whose images cannot be built is refused like a broken
workflow.
A version whose `.fact/project.yaml` declares a `fact` range excluding this fact version is refused before its
workflows are imported, and so is one that fails the rest of `fact.sdk.check` (`python -m fact.sdk.check`): a workflow
importing more of fact than `fact.sdk`, a prompt or script it names missing, an invalid step declaration. A version's config version is the git tree hash of `.fact/` at its SHA, so commits outside
`.fact/` keep it, and its build id is `<factory SHA[:12]>+<config version>`.
"""

import contextlib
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
from fact.core.factory_project import is_factory
from fact.core.generations import SHORT_SHA, version_id
from fact.core.logging import get_logger
from fact.core.pins import PROJECTS_SUBDIR, TRASH_PREFIX
from fact.core.pools import DEFAULT_POOL, RunnerPoolSettings
from fact.core.project_config import (
    FACT_DIR,
    PROJECT_FILE,
    SANDBOX_NAME,
    ConfigError,
    ProjectConfig,
    for_project,
    incompatible,
    load_project_config,
    project_pool,
)
from fact.core.sandboxes import SANDBOXES_SUBDIR
from fact.core.settings import REPO_ROOT, Settings, get_settings
from fact.sdk import check
from fact.sdk.base import FactWorkflow
from fact.worker.git_push import run_git
from fact.worker.runners.workspace_files import make_writable_and_retry
from fact.worker.sandboxes import SandboxError, build_sandboxes
from temporalio.worker.workflow_sandbox import SandboxedWorkflowRunner, SandboxRestrictions

log = get_logger(__name__)

UNKNOWN_FACTORY = "unknown"  # the factory is not a git checkout
_PROJECT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
_TREE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")  # SHA-1, or SHA-256 in a repository using it
# Imported outside the sandbox and shared with it: the SDK (and the core types it uses), pydantic, rich (logging).
SANDBOX_PASSTHROUGH = ("fact", "pydantic", "pydantic_core", "rich")

RemoteUrl = Callable[[str], str]  # `owner/repo` to its clone URL


class WorkflowLoadError(Exception):
    """A project's workflows could not be checked out or imported; the message names the project or file."""

    def __init__(self, message: str, *, home_sha: str | None = None, sandbox: str | None = None) -> None:
        super().__init__(message)
        self.home_sha = home_sha  # the version refused, once known
        self.sandbox = sandbox  # the sandbox whose folder or build failed, if that is why


class IncompatibleProjectError(WorkflowLoadError):
    """
    The version does not work with this fact version: it fails `fact.sdk.check`.

    Its `fact` range excludes this version, a workflow does not import, or what it imports or declares is invalid.
    The worker records it as refused incompatible, so the API holds its tasks and refuses its runs (409).
    """


@dataclass(frozen=True)
class ProjectWorkflows:
    project: str
    home: str  # owner/repo
    home_sha: str
    checkout: Path
    version: str  # `<factory SHA[:12]>+<config version>`: the worker deployment build id
    workflows: tuple[type[FactWorkflow], ...]
    # the factory pool the version's `.fact/project.yaml` names, and its own default sandbox
    pool: RunnerPoolSettings = field(default_factory=lambda: RunnerPoolSettings(name=DEFAULT_POOL))
    sandbox_images: Mapping[str, str] = field(default_factory=dict)  # sandbox name -> image tag (`docker` pool)
    config_version: str = ""  # the git tree hash of `.fact/` at `home_sha`
    default_sandbox: str | None = None  # for a workflow naming no sandbox (`docker` pool)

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
        msg = f"git {' '.join(args)} failed ({code}) in {cwd}: {' '.join(lines)}"
        raise WorkflowLoadError(msg)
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
    msg = f"{url} has no default branch (empty repository?)"
    raise WorkflowLoadError(msg)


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


def pinned_projects(pinned_dir: Path) -> set[str]:
    """Return each project with a folder under `pinned_dir/projects/`, pinned or being removed."""
    folder = pinned_dir / PROJECTS_SUBDIR
    if not folder.is_dir():
        return set()
    return {p.name for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")}


def remove_project_pins(pinned_dir: Path, project: str) -> None:
    """
    Delete `pinned_dir/projects/<project>/`: each checkout renamed `.trash-<name>.<pid>` first, then the folder.

    The rename keeps a checkout deleted half way from being taken for a pin; another process removing the same
    folder (the control worker and a runner share `pinned_dir` in dev) is not an error. Raise `OSError` when a
    checkout cannot be renamed or deleted (a file still held on Windows): the caller tries again later.
    """
    folder = pinned_dir / PROJECTS_SUBDIR / project
    if not folder.is_dir():
        return
    for child in sorted(folder.iterdir()):
        trash = child
        if not child.name.startswith(TRASH_PREFIX):
            trash = child.with_name(f"{TRASH_PREFIX}{child.name}.{os.getpid()}")
            try:
                child.rename(trash)
            except FileNotFoundError:
                continue  # another process took it
        if trash.is_dir() and not trash.is_symlink():
            shutil.rmtree(trash, onexc=_writable_unless_gone)
        else:
            trash.unlink(missing_ok=True)
    with contextlib.suppress(FileNotFoundError):
        folder.rmdir()


def _writable_unless_gone(func: Callable[[str], object], path: str, exc: BaseException) -> None:
    if not isinstance(exc, FileNotFoundError):
        make_writable_and_retry(func, path, exc)


class _WorkflowFinder(importlib.abc.MetaPathFinder):
    """Finds the loaded workflow modules by their unique names, in the host and inside the workflow sandbox."""

    def __init__(self) -> None:
        self.files: dict[str, Path] = {}

    def find_spec(
        self, fullname: str, path: Sequence[str] | None = None, target: ModuleType | None = None  # noqa: ARG002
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
        raise IncompatibleProjectError(msg) from exc  # "the workflows import" is part of the check


def load_workflows(project: str, checkout: Path, sha: str) -> tuple[type[FactWorkflow], ...]:
    """Import every `.fact/workflows/*.py` of the checkout (sorted, `_`-prefixed files skipped)."""
    found: list[type[FactWorkflow]] = []
    for file in check.workflow_files(checkout / FACT_DIR):
        found.extend(check.workflow_classes(_import(module_name(project, sha, file), file)))
    return tuple(found)


def _refuse(project: str, problems: list[check.Problem]) -> None:
    """Refuse the version when `fact.sdk.check` found problems, naming each one."""
    if problems:
        msg = f"project {project}: {FACT_DIR}/ fails fact.sdk.check: " + "; ".join(str(p) for p in problems)
        raise IncompatibleProjectError(msg)


def checked_workflows(
    project: str, checkout: Path, sha: str, config: ProjectConfig | None
) -> tuple[type[FactWorkflow], ...]:
    """Check the workflow files, load them, then check what they declare (`fact.sdk.check`); refuse on a problem."""
    fact_dir = checkout / FACT_DIR
    _refuse(project, check.repo_config_problems(fact_dir) + check.static_problems(fact_dir))
    workflows = load_workflows(project, checkout, sha)
    problems = check.workflow_problems(workflows, fact_dir)
    if config is not None:
        problems += check.config_names_problems(config, workflows)
    _refuse(project, problems)
    return workflows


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

    Without `sha`, the home repository's default-branch SHA now (a generation's first start, or no generation). The
    pool it names is one of `settings.pools` (the process's settings by default). On a `docker` pool a runner
    (`build_sandboxes`) builds or finds its sandbox images; the control worker never runs a container, so it only
    checks each sandbox's folder exists and needs no Docker (`docs/spec/09-runners-and-harnesses.md`).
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
) -> ProjectWorkflows:
    """
    Check and import the `.fact/` of `checkout` at (home SHA, config version, factory SHA).

    On a `docker` pool, check each sandbox's folder exists and, when `build_sandboxes` (a runner), build its images.
    """
    sha, config_version, factory = shas
    config = project_config_of(checkout, factory=is_factory(project))
    if config is not None:
        config = for_project(project, config, settings or get_settings())
        if reason := incompatible(config):
            raise IncompatibleProjectError(reason)
    pool = _pool(config, settings or get_settings())
    default_sandbox = config.default_sandbox if config is not None else None
    workflows = checked_workflows(project, checkout, sha, config)
    images: Mapping[str, str] = {}
    if pool.kind == "docker":
        names = _sandbox_names(project, checkout, default_sandbox, workflows)
        images = await _sandbox_images(project, checkout, names) if build_sandboxes else {}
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
    return ProjectWorkflows(
        project, home, sha, checkout, version, workflows, pool, images, config_version, default_sandbox
    )


def _pool(config: ProjectConfig | None, settings: Settings) -> RunnerPoolSettings:
    """Return the factory pool the config names (`local` without a config); refuse a pool the settings lack."""
    if config is None:
        return settings.pool(DEFAULT_POOL) or RunnerPoolSettings(name=DEFAULT_POOL)
    try:
        return project_pool(config, settings)
    except ConfigError as exc:
        raise IncompatibleProjectError(str(exc)) from exc


def project_config_of(checkout: Path, *, factory: bool = False) -> ProjectConfig | None:
    """
    Return the checkout's `.fact/project.yaml`; None for a home without one (the default `local` pool, no range).

    `factory`: it is the factory project's, loaded from the pin (`factory_loader`), so read by its relaxed schema.
    """
    if not (checkout / FACT_DIR / PROJECT_FILE).is_file():
        return None
    try:
        return load_project_config(checkout, factory=factory)
    except ConfigError as exc:
        raise WorkflowLoadError(str(exc)) from exc


async def config_tree(url: str, checkout: Path, sha: str) -> str:
    """
    Return the `.fact/` tree hash at `sha`, fetched into an existing clone of the home: no checkout, nothing imported.

    `sha` is the default branch's head (`default_branch_sha`), so fetching the remote's `HEAD` brings it.
    """
    await _git(["fetch", "--quiet", url, "HEAD"], checkout)
    return await config_version_of(checkout, sha)


async def config_version_of(checkout: Path, sha: str) -> str:
    """Return the git tree hash of `.fact/` at `sha`: the same for every commit that leaves `.fact/` as it is."""
    tree = await _git(["rev-parse", "--verify", f"{sha}:{FACT_DIR}"], checkout)
    if not _TREE.match(tree):
        msg = f"{checkout}: no {FACT_DIR}/ folder at {sha}"
        raise WorkflowLoadError(msg)
    return tree


def _sandbox_names(
    project: str, checkout: Path, default_sandbox: str | None, workflows: tuple[type[FactWorkflow], ...]
) -> set[str]:
    """Return every sandbox the workflows name (or the project's default for those naming none), each folder there."""
    names: set[str] = set()
    for cls in workflows:
        name = cls.sandbox or default_sandbox
        if name is None:
            msg = f"project {project}: workflow {cls.__name__} names no sandbox and the project has no default_sandbox"
            raise WorkflowLoadError(msg)
        if not re.match(SANDBOX_NAME, name):
            msg = f"project {project}: workflow {cls.__name__} names an invalid sandbox {name!r}"
            raise WorkflowLoadError(msg)
        if not (checkout / SANDBOXES_SUBDIR / name).is_dir():
            msg = f"project {project}: sandbox {name!r} has no folder {SANDBOXES_SUBDIR.as_posix()}/{name}/"
            raise WorkflowLoadError(msg, sandbox=name)
        names.add(name)
    return names


async def _sandbox_images(project: str, checkout: Path, names: set[str]) -> Mapping[str, str]:
    """Build (or find) each named sandbox's image and return its tag; refuse the version if one fails."""
    try:
        return await build_sandboxes(project, checkout, names)
    except SandboxError as exc:
        raise WorkflowLoadError(str(exc), sandbox=exc.sandbox) from exc
