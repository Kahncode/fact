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
version whose images cannot be built is refused like a broken workflow, and so is one whose workflow's `sandbox_args`
the pool's entry refuses (`fact.core.sandbox_args`).
A version whose `.fact/project.yaml` declares a `fact` range excluding this fact version is refused before its
workflows are imported, and so is one that fails the rest of `fact.sdk.check` (`python -m fact.sdk.check`): a workflow
importing more of fact than `fact.sdk`, a prompt or script it names missing, an invalid step declaration. A runner refuses a version whose harnesses reference a secret its environment does not supply
(`fact.worker.secrets`), a `machine` refusal. A version's config version is the git tree hash of `.fact/` at its SHA, so commits outside
`.fact/` keep it, and its build id is `<factory SHA[:12]>+<config version>`. A home whose `.fact/project.yaml` names a
base (`extends`) is laid over it first (`fact.worker.bases`): the combined `.fact/` is what is checked, imported and
served, and its config version is the base's tree and the home's together, so a base moving makes a new version.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path

from fact.core.factory_project import PROJECT_NAME, is_factory
from fact.core.generations import version_id
from fact.core.logging import get_logger
from fact.core.project_config import (
    ProjectConfig,
    for_project,
    project_pool,
)
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings, get_settings
from fact.worker.bases import Bases, combined_checkout, extends_of
from fact.worker.home_git import (
    UNKNOWN_FACTORY,
    config_tree,
    config_version_of,
    default_branch_sha,
    factory_sha,
    pinned_checkout,
)
from fact.worker.load_errors import IncompatibleProjectError, WorkflowLoadError
from fact.worker.project_version import ProjectWorkflows
from fact.worker.secrets import check_secrets, missing_choice_secrets, runner_secrets
from fact.worker.version_checks import (
    check_range,
    check_sandbox_args,
    pool_of,
    project_config_of,
    sandbox_images,
    sandbox_names,
)
from fact.worker.workflow_imports import checked_workflows
from temporalio.worker.workflow_sandbox import SandboxedWorkflowRunner, SandboxRestrictions

__all__ = [  # the loader's own, and the home's git it loads through (`home_git`), as its callers import them
    "UNKNOWN_FACTORY",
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
    build_sandboxes: bool = True,
    bases: Bases | None = None,
    base_sha: str | None = None,
) -> ProjectWorkflows:
    """
    Load `project`'s workflows from a checkout of its home repository at `sha`.

    A home whose `.fact/project.yaml` names a base (`extends`) is laid over it (`fact.worker.bases`), the base at
    `base_sha` when given (a version a generation recorded), else `stock` at `factory` or its ref's SHA now, and its
    config version is both trees' (`fact.sdk.extends.combined_version`); a home without one loads as it always did.

    Without `sha`, the home repository's default-branch SHA now (a generation's first start, or no generation). Its
    pool is the one of its own pools its config names (the factory project's: the factory's). A runner
    (`build_sandboxes`) running the pool `docker` builds or finds its sandbox images; the control worker never runs a
    container and needs no Docker (`docs/spec/runners.md`).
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
        bases = bases or Bases.of(settings or get_settings(), remote_url)
        found = (bases, base_sha)
        return await load_home(
            project, home, checkout, (sha, factory), settings, bases=found, build_sandboxes=build_sandboxes
        )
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
    as the factory project's and which routes nothing.

    Its modules are named by `module_key`, else the home SHA: a version extending a base passes its config version,
    since one home SHA may then load on several bases.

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
        config = project_config_of(checkout, factory=builtin or is_factory(project))
        if config is not None:
            config = for_project(project, config, settings)
        check_range(config)
        pool = pool_of(project, config)
        run = settings.runner.entry(pool.name) if build_sandboxes else None  # a runner runs a pool as its entry says
        docker = build_sandboxes and pool.runner_workflow is None and (run is None or run.type == "docker")
        default_sandbox = config.default_sandbox if config is not None else None
        workflows, hooks = checked_workflows(
            project, checkout, module_key or sha, config, route=not (builtin or is_factory(project))
        )
        choices_missing: tuple[str, ...] | None = None  # the control worker holds no runner's secrets
        if secrets is not None or build_sandboxes:
            held = runner_secrets(pool.name) if secrets is None else secrets
            check_secrets(project, workflows, held)
            choices_missing = tuple(missing_choice_secrets(workflows, held))
        images: Mapping[str, str] = {}
        if docker or pool.runner_workflow is not None:  # a `github` pool's job builds its images itself
            names = sandbox_names(project, checkout, default_sandbox, workflows)
            # a `github` pool's job runs its container as a default entry does
            check_sandbox_args(project, workflows, run if docker and run is not None else RunnerPool(pool=pool.name))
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
        choices_missing=choices_missing,
        built_in=builtin,
    )
