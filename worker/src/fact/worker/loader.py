"""
Load each project's workflows from its home repository, pinned to one SHA.

For a project: ask the home repository for its default branch's SHA (`git ls-remote`), clone it and check that SHA
out detached at `pinned_dir/projects/<project>/<sha>` (reused when it is already there), and import
`.fact/workflows/*.py` under module names unique to the project and SHA. The modules are found by a meta path finder,
so the workflow sandbox can import them again by name. Its project hooks, `.fact/hooks/*.py`, are imported next, as
`fact_project_<project>_<sha>.hooks.<stem>` beside its workflow modules (`fact.sdk.check_hooks`), so a hook imports
the very workflow classes its version registers; the `fact.hook` workflow calls them (`hook_workflow.py`). A version is
served on every pool of its project the runner serves (`pools`, keyed `<project>/<pool>`; `version_pools.py`), each run
as its entry says (`runner.pools`, else `docker`): with one run `docker`, the runner builds the sandbox images its
workflows name (`sandboxes.py`); a version whose images cannot be built is refused like a broken workflow, and so is one
whose workflow's `sandbox_args` one of those pools' entries refuses (`fact.core.sandbox_args`).
A version whose `.fact/project.yaml` declares a `fact` range excluding this fact version is refused before its
workflows are imported, and so is one that fails the rest of `fact.sdk.check` (`python -m fact.sdk.check`): a workflow
importing more of fact than `fact.sdk`, a prompt or script it names missing, an invalid step declaration, a wrong type.
A secret its harnesses reference and the runner lacks refuses nothing (`fact.sdk.runner_configuration`). A version's
config version is the git tree hash of `.fact/` at its SHA, so commits outside `.fact/` keep it, and its build id is `<factory SHA[:12]>+<config version>`. A home whose `.fact/project.yaml` names a
base (`extends`) is laid over it first (`fact.worker.bases`): the combined `.fact/` is what is checked, imported and
served, and its config version is the base's tree and the home's together, so a base moving makes a new version.
"""

import asyncio
import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path

from fact.core.generations import version_id
from fact.core.logging import get_logger
from fact.core.project_config import ProjectConfig, project_pools
from fact.core.project_names import PROJECT_NAME
from fact.core.settings import Settings, get_settings
from fact.worker.bases import Bases, combined_checkout, extends_of
from fact.worker.home_git import (
    UNKNOWN_FACTORY,
    Home,
    config_tree,
    config_version_of,
    default_branch_sha,
    factory_sha,
    pinned_checkout,
)
from fact.worker.load_errors import IncompatibleProjectError, WorkflowLoadError
from fact.worker.project_version import ProjectWorkflows
from fact.worker.version_checks import check_range, project_config_of
from fact.worker.version_pools import pool_choices_missing, pool_entries, pool_images, served_first
from fact.worker.workflow_imports import checked_workflows, refuse_wrong_types
from temporalio.worker.workflow_sandbox import SandboxedWorkflowRunner, SandboxRestrictions

__all__ = [  # the loader's own, and the home's git it loads through (`home_git`), as its callers import them
    "UNKNOWN_FACTORY",
    "Home",
    "IncompatibleProjectError",
    "ProjectWorkflows",
    "WorkflowLoadError",
    "config_tree",
    "config_version_of",
    "default_branch_sha",
    "factory_sha",
    "load_checkout",
    "load_home",
    "load_project",
    "sandbox_runner",
    "version_id",
]

log = get_logger(__name__)

_PROJECT = re.compile(PROJECT_NAME)
_SHA = re.compile(r"^[0-9a-f]{40}$")
# Imported outside the sandbox and shared with it: the SDK (and the core types it uses), pydantic, rich (logging).
SANDBOX_PASSTHROUGH = ("fact", "pydantic", "pydantic_core", "rich")

RemoteUrl = Callable[[str], str]  # `owner/repo` to its clone URL


def sandbox_runner() -> SandboxedWorkflowRunner:
    return SandboxedWorkflowRunner(
        restrictions=SandboxRestrictions.default.with_passthrough_modules(*SANDBOX_PASSTHROUGH)
    )


async def load_project(  # noqa: PLR0913
    project: str,
    home: str,
    remote_url: RemoteUrl,
    pinned_dir: Path,
    factory: str,
    *,
    sha: str | None = None,
    settings: Settings | None = None,
    bases: Bases | None = None,
    base_sha: str | None = None,
) -> ProjectWorkflows:
    """
    Load `project`'s workflows from a checkout of its home repository at `sha`.

    A home whose `.fact/project.yaml` names a base (`extends`) is laid over it (`fact.worker.bases`), the base at
    `base_sha` when given (a version a generation recorded), else `stock` at `factory` or its ref's SHA now, and its
    config version is both trees' (`fact.sdk.extends.combined_version`); a home without one loads as it always did.

    Without `sha`, the home repository's default-branch SHA now (a generation's first start, or no generation). A runner
    running one of its pools `docker` builds or finds its sandbox images. A home GitHub refuses the machine is read with
    the API's token (`bases.read_token`, `fact.worker.home_git`).
    """
    if not _PROJECT.match(project):
        msg = f"invalid project name {project!r}"
        raise WorkflowLoadError(msg)
    if sha is not None and not _SHA.match(sha):
        msg = f"invalid home SHA {sha!r} for project {project!r}"
        raise WorkflowLoadError(msg)
    bases = bases or Bases.of(settings or get_settings(), remote_url)
    source = Home(project, home, remote_url(home), bases.read_token)
    pinned_dir.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 - one directory, instant
    if sha is None:
        sha = await default_branch_sha(source, pinned_dir)
    try:
        checkout = await pinned_checkout(source, pinned_dir, sha)
        found = (bases, base_sha)
        return await load_home(project, home, checkout, (sha, factory), settings, bases=found)
    except WorkflowLoadError as exc:
        exc.home_sha = sha
        raise


async def load_home(  # noqa: PLR0913 - options are keyword-only
    project: str,
    home: str,
    checkout: Path,
    shas: tuple[str, str],
    settings: Settings | None,
    *,
    bases: tuple[Bases, str | None],
    build_sandboxes: bool = True,
    secrets: Mapping[str, str] | None = None,
) -> ProjectWorkflows:
    """
    Load the `.fact/` of a home checkout at (home SHA, factory SHA), laid over its base when it names one.

    `bases`: what resolves the base, and the base's SHA when a generation recorded it (else `stock` at the factory SHA,
    a repository base at its ref's SHA now).
    """
    (sha, factory), (resolver, base_sha) = shas, bases
    config_version = await config_version_of(checkout, sha)
    extends = extends_of(checkout)
    if extends is None:
        resolver.forget(project)
        return await load_checkout(
            project,
            home,
            checkout,
            (sha, config_version, factory),
            settings,
            build_sandboxes=build_sandboxes,
            secrets=secrets,
        )
    base, base_dir = await resolver.resolve(project, extends, factory, sha=base_sha)
    root, combined = await combined_checkout(checkout, config_version, base, base_dir)
    loaded = await load_checkout(
        project,
        home,
        root,
        (sha, combined, factory),
        settings,
        build_sandboxes=build_sandboxes,
        secrets=secrets,
        module_key=combined,
    )
    return replace(loaded, base=base, home_tree=config_version, home_checkout=checkout)


async def load_checkout(  # noqa: PLR0913 - options are keyword-only
    project: str,
    home: str,
    checkout: Path,
    shas: tuple[str, str, str],
    settings: Settings | None,
    *,
    build_sandboxes: bool = True,
    secrets: Mapping[str, str] | None = None,
    module_key: str | None = None,
    builtin: bool = False,
) -> ProjectWorkflows:
    """
    Check and import the `.fact/` of `checkout` at (home SHA, config version, factory SHA).

    `builtin`: fact's built-in workflows' `builtin/.fact/` (`fact.worker.builtin_loader`), whose `project.yaml` is read
    by its own schema (`BuiltinConfig`) and which routes nothing.

    Its modules are named by `module_key`, else the home SHA: a version extending a base passes its config version,
    since one home SHA may then load on several bases.

    A runner (`build_sandboxes`) runs each pool of the project it serves as its entry says (`runner.pools`, else
    `docker`): with one run `docker`, it checks each sandbox's folder exists and builds its images; all `local`, none.
    With a `github` pool declared the folders are checked, and the job builds the images itself, from the home SHA.
    A runner names which secrets of its chats' choices its environment lacks: `secrets`, else (`build_sandboxes`) its
    own for each of those pools (`fact.worker.secrets.runner_secrets`). A secret it lacks never refuses the version.
    """
    sha, config_version, factory = shas
    config: ProjectConfig | None = None
    pool_key = ""  # named by a refusal once its `project.yaml` is read
    try:
        settings = settings or get_settings()
        config = project_config_of(checkout, built_in=builtin)
        declared = project_pools(project, config)
        entries = pool_entries(declared, settings) if build_sandboxes else []  # else: a job's, on no pool served here
        pool, run = served_first(declared, entries)
        pool_key = pool.name if config is not None else ""
        check_range(config)
        default_sandbox = config.default_sandbox if config is not None else None
        workflows, hooks = checked_workflows(project, checkout, module_key or sha, config, route=not builtin)
        await asyncio.to_thread(refuse_wrong_types, project, checkout)  # ty's process: the worker serves on meanwhile
        choices_missing: tuple[str, ...] | None = None  # None: not checked
        if secrets is not None or build_sandboxes:
            choices_missing = pool_choices_missing(workflows, entries, secrets)
        images = await pool_images(project, checkout, default_sandbox, workflows, declared=declared, entries=entries)
    except WorkflowLoadError as exc:
        exc.pool = exc.pool or pool_key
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
        choices_missing=choices_missing,
        built_in=builtin,
        pools=tuple(declared),
    )
